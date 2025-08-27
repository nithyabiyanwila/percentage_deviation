# rowcount.py — robust parser + deviation charts for muon .log files
# Time from col 6 (or 6–10 if split). Counts from cols 1,3,4,5.
# Adds Deviation(%) charts for the three coincidence columns.

from __future__ import annotations
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Muon Log Dashboard", layout="wide")
st.title("Muon Detector Log Dashboard")
st.caption("Upload a .log file. Time from column 6 (or 6–10 if split). Counts from columns 1, 3, 4, 5.")

# ---------------- Sidebar ----------------
st.sidebar.header("Upload")
file = st.sidebar.file_uploader("Choose a .log/.txt/.csv", type=["log", "txt", "csv"])

st.sidebar.header("Parsing")
sep_mode = st.sidebar.selectbox(
    "Separator",
    ["Spaces (1+ spaces)", "Comma (,)", "Tab (\\t)", "Auto (comma / tab / spaces)"],
    index=0,
)
has_header = st.sidebar.checkbox("File has a header row", value=False)
skip_rows = st.sidebar.number_input("Skip first N lines", min_value=0, value=0, step=1)

st.sidebar.header("Column mapping (1-based)")
time_col_1b = st.sidebar.number_input("Time column (start)", min_value=1, value=6, step=1)
c1_1b = st.sidebar.number_input("Column 1 — Total (per minute)",  min_value=1, value=1, step=1)
c3_1b = st.sidebar.number_input("Column 3 — Top + Middle",        min_value=1, value=3, step=1)
c4_1b = st.sidebar.number_input("Column 4 — Top + Bottom",        min_value=1, value=4, step=1)
c5_1b = st.sidebar.number_input("Column 5 — Middle + Bottom",     min_value=1, value=5, step=1)

timestamp_split_5 = st.sidebar.checkbox(
    "Timestamp is split across 5 columns (Fri | Aug | 23 | 17:02:07 | 2024)",
    value=True,
)

st.sidebar.header("Time format")
custom_fmt = st.sidebar.text_input("Custom datetime format", value="%a %b %d %H:%M:%S %Y")

st.sidebar.header("Performance")
max_points = st.sidebar.slider("Max points per chart", 1_000, 200_000, 10_000, step=1_000)

# Deviation alerting
st.sidebar.header("Deviation settings")
dev_threshold = st.sidebar.slider("Flag deviations over (%)", 0.0, 200.0, 10.0, step=0.5)

def sep_and_engine(mode: str):
    if "Spaces" in mode: return r"[ ]+", "python"
    if "Comma"  in mode: return ",", "c"
    if "Tab"    in mode: return "\t", "python"
    return r"[,\t ]+", "python"

sep, engine = sep_and_engine(sep_mode)

@st.cache_data(show_spinner=False)
def load_df(_file, sep, engine, header_flag, skip_rows):
    # read as strings; pass low_memory only when using C engine
    kwargs = dict(sep=sep, engine=engine, dtype=str, skiprows=skip_rows, on_bad_lines="skip")
    if engine == "c":
        kwargs["low_memory"] = False
    return pd.read_csv(_file, header=(0 if header_flag else None), **kwargs)

def clean_numeric(s: pd.Series) -> pd.Series:
    s2 = s.astype(str).str.strip()
    s2 = s2.str.replace(",", "", regex=False)
    s2 = s2.str.replace(r"\b(None|nan|NaN)\b", "", regex=True)
    s2 = s2.str.replace(r"[^0-9.\-eE]", "", regex=True)  # keep digits, dot, minus, exponent
    return pd.to_numeric(s2, errors="coerce")

def to_datetime_joined(df: pd.DataFrame, start_idx: int, fmt: str, split5: bool) -> pd.Series:
    if split5:
        parts = [df.iloc[:, start_idx + k].astype(str).str.strip() for k in range(5)]
        txt = parts[0] + " " + parts[1] + " " + parts[2] + " " + parts[3] + " " + parts[4]
    else:
        txt = df.iloc[:, start_idx].astype(str).str.strip()
    return pd.to_datetime(txt, format=fmt, errors="coerce")

# ---------------- Main ----------------
if not file:
    st.info("⬅️ Upload a .log file to begin.")
    st.stop()

df = load_df(file, sep=sep, engine=engine, header_flag=has_header, skip_rows=skip_rows)

with st.expander("Raw file peek (first 5 rows, first 12 columns)"):
    st.dataframe(df.iloc[:5, :min(12, df.shape[1])], use_container_width=True)

# 1-based → 0-based
t0 = time_col_1b - 1
i1, i3, i4, i5 = c1_1b - 1, c3_1b - 1, c4_1b - 1, c5_1b - 1

max_needed = max(i1, i3, i4, i5, t0 if not timestamp_split_5 else t0 + 4)
if df.shape[1] <= max_needed:
    st.error(f"File has {df.shape[1]} columns; you referenced index {max_needed}. "
             f"Check separator/mapping/split toggle, or increase 'Skip first N lines'.")
    st.stop()

# Parse time
time = to_datetime_joined(df, t0, custom_fmt, timestamp_split_5)
if time.isna().all():
    with st.expander("Preview of raw time values"):
        cols = list(range(t0, t0 + (5 if timestamp_split_5 else 1)))
        st.dataframe(df.iloc[:10, cols], use_container_width=True)
    st.error("Time parse failed. Verify separator, 'split 5' toggle, and the format (%a %b %d %H:%M:%S %Y).")
    st.stop()

# Clean numeric columns
total     = clean_numeric(df.iloc[:, i1])
top_mid   = clean_numeric(df.iloc[:, i3])
top_bot   = clean_numeric(df.iloc[:, i4])
mid_bot   = clean_numeric(df.iloc[:, i5])

work = pd.DataFrame({
    "time":             time,
    "Total (per min)":  total,
    "Top + Middle":     top_mid,
    "Top + Bottom":     top_bot,
    "Middle + Bottom":  mid_bot,
}).dropna(subset=["time"]).sort_values("time").reset_index(drop=True)

# --- Deviation (%) for coincidence columns ---
coinc_cols = ["Top + Middle", "Top + Bottom", "Middle + Bottom"]
means = {c: work[c].mean(skipna=True) for c in coinc_cols}

for c in coinc_cols:
    m = means[c]
    if pd.notna(m) and m != 0:
        work[f"{c} Δ%"] = (work[c].sub(m).abs() / m) * 100.0
    else:
        work[f"{c} Δ%"] = pd.NA

# Diagnostics
valid_counts = {c: work[c].notna().sum() for c in ["Total (per min)"] + coinc_cols}
st.info(
    f"Rows after time-parse: {len(work):,} | "
    f"Valid points — Total:{valid_counts['Total (per min)']:,}, "
    f"T+M:{valid_counts['Top + Middle']:,}, "
    f"T+B:{valid_counts['Top + Bottom']:,}, "
    f"M+B:{valid_counts['Middle + Bottom']:,}"
)

# Downsample for plotting
n = len(work)
stride = max(1, n // max_points)
plot = work.iloc[::stride].copy()

tabs = st.tabs(["Counts", "Deviation (%)"])

# -------- Counts tab --------
with tabs[0]:
    c1col, c2col = st.columns(2)
    with c1col:
        st.subheader("Column 1 — Total (per minute)")
        st.line_chart(plot.set_index("time")[["Total (per min)"]])
    with c2col:
        st.subheader("Column 3 — Top + Middle")
        st.line_chart(plot.set_index("time")[["Top + Middle"]])
    c3col, c4col = st.columns(2)
    with c3col:
        st.subheader("Column 4 — Top + Bottom")
        st.line_chart(plot.set_index("time")[["Top + Bottom"]])
    with c4col:
        st.subheader("Column 5 — Middle + Bottom")
        st.line_chart(plot.set_index("time")[["Middle + Bottom"]])

# -------- Deviation tab --------
with tabs[1]:
    m1, m2, m3 = st.columns(3)
    m1.metric("Mean (Top+Middle)", f"{means['Top + Middle']:.3f}" if pd.notna(means['Top + Middle']) else "—")
    m2.metric("Mean (Top+Bottom)", f"{means['Top + Bottom']:.3f}" if pd.notna(means['Top + Bottom']) else "—")
    m3.metric("Mean (Middle+Bottom)", f"{means['Middle + Bottom']:.3f}" if pd.notna(means['Middle + Bottom']) else "—")

    d1, d2 = st.columns(2)
    with d1:
        st.subheader("Deviation % — Top + Middle")
        st.line_chart(plot.set_index("time")[["Top + Middle Δ%"]])
    with d2:
        st.subheader("Deviation % — Top + Bottom")
        st.line_chart(plot.set_index("time")[["Top + Bottom Δ%"]])

    d3 = st.container()
    with d3:
        st.subheader("Deviation % — Middle + Bottom")
        st.line_chart(plot.set_index("time")[["Middle + Bottom Δ%"]])

    # Flag large deviations
    flagged = work[["time", "Top + Middle Δ%", "Top + Bottom Δ%", "Middle + Bottom Δ%"]].copy()
    over = flagged[
        (flagged["Top + Middle Δ%"] > dev_threshold) |
        (flagged["Top + Bottom Δ%"] > dev_threshold) |
        (flagged["Middle + Bottom Δ%"] > dev_threshold)
    ].dropna(how="all", subset=["Top + Middle Δ%", "Top + Bottom Δ%", "Middle + Bottom Δ%"])

    st.markdown(f"**Points exceeding {dev_threshold:.1f}% deviation**")
    st.dataframe(over.head(500), use_container_width=True)

# Download cleaned data (includes Δ% columns)
st.download_button(
    "Download cleaned CSV (with deviation columns)",
    data=work.to_csv(index=False).encode(),
    file_name="muon_cleaned_with_deviation.csv",
    mime="text/csv",
)
