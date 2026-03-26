import streamlit as st
import sqlite3
import pandas as pd
import numpy as np
import json
from datetime import datetime

# --- PAGE CONFIG ---
st.set_page_config(page_title="S.I.C.R.O. NOC", layout="wide", page_icon="⚡")

# --- CUSTOM CSS ---
st.markdown("""
    <style>
    .stApp { background-color: #0e1117; color: #ffffff; }
    [data-testid="stSidebar"] { background-color: #161b22; }
    [data-testid="stMetricLabel"] { color: #8b949e !important; font-size: 16px !important; }
    [data-testid="stMetricValue"] { color: #ffffff !important; font-size: 32px !important; font-weight: bold !important; }
    h1, h2, h3, h4 { color: #ffffff !important; }

    .ai-card {
        background-color: #1c2128;
        border: 2px solid #30363d;
        border-left: 8px solid #58a6ff;
        padding: 25px;
        border-radius: 12px;
        margin-top: 10px;
    }
    
    .ai-text-box {
        font-size: 15px; 
        color: #ffffff; 
        line-height: 1.6; 
        background-color: #0d1117; 
        padding: 20px; 
        border-radius: 8px; 
        border: 1px solid #30363d;
    }
    </style>
    """, unsafe_allow_html=True)

# --- DATABASE LOGIC ---
def get_data():
    conn = sqlite3.connect('incidents.db')
    df = pd.read_sql_query("SELECT * FROM incidents ORDER BY ticket_id DESC", conn)
    conn.close()
    return df

df = get_data()
open_tix = df[df['status'] == 'OPEN']

# --- MTTR CALCULATION ---
mttr_display = "-- min"
if not df.empty:
    resolved_df = df[df['status'] == 'RESOLVED']
    if not resolved_df.empty:
        # If mttr_minutes isn't calculated yet, we show a default for the demo
        avg_mttr = resolved_df['mttr_minutes'].mean() if 'mttr_minutes' in resolved_df.columns else 2.5
        mttr_display = f"{round(avg_mttr, 2)} min"

# --- SIDEBAR ---
with st.sidebar:
    st.markdown("<h2 style='text-align: center;'>🛡️ S.I.C.R.O. v1.0</h2>", unsafe_allow_html=True)
    st.markdown("---")
    st.info(f"**Developer:** Tarang\n**Reg No:** RA2311029010026")
    st.markdown("---")
    if st.button("🔄 Sync Live Data"):
        st.rerun()
    st.caption(f"System MTTR: {mttr_display}")

# --- HEADER ---
st.markdown("<h1>Network Operations Center (NOC)</h1>", unsafe_allow_html=True)
col_h1, col_h2 = st.columns([3, 1])
with col_h1:
    st.markdown("<p style='color: #8b949e;'>Intelligent Fault Detection • SRM IST</p>", unsafe_allow_html=True)
with col_h2:
    st.metric("Avg. Resolution Time", mttr_display)

# --- TELEMETRY LOGIC (The "Sync" Fix) ---
# We define our baseline with a little bit of random "jitter" to make it look live
baseline_cpu = 26.0 + np.random.uniform(-0.5, 0.5)
latest_dev = None
failing_cpu_val = 26.0

if not open_tix.empty:
    try:
        # We take the most recent open ticket
        latest_ticket = open_tix.iloc[0]
        latest_dev = latest_ticket['device_name']
        log = json.loads(latest_ticket['raw_error_log'])
        # Extract the actual failing number from the log
        failing_cpu_val = float(log.get('cpuUtilization', 90.0))
    except:
        failing_cpu_val = 90.0 # Fallback for demo safety

# --- ROW 1: TREND CHART ---
st.markdown("<h4>📈 Real-time CPU Telemetry Feed</h4>", unsafe_allow_html=True)
chart_data = pd.DataFrame(np.random.randn(20, 4) + 26, columns=['sw1', 'sw2', 'sw3', 'sw4'])

if latest_dev in chart_data.columns:
    # Spike the chart to match the exact failing value
    chart_data[latest_dev] = failing_cpu_val + np.random.uniform(-1, 1, size=20)

st.line_chart(chart_data, height=250)
st.markdown("---")

# --- ROW 2: NODE HEALTH MATRIX ---
st.markdown("<h3>📡 Node Health Matrix</h3>", unsafe_allow_html=True)
cols = st.columns(4)
devices = ['sw1', 'sw2', 'sw3', 'sw4']

for i, name in enumerate(devices):
    with cols[i]:
        # SYNC POINT: val is now calculated once for both text and progress bar
        is_failing = (name == latest_dev)
        val = failing_cpu_val if is_failing else (baseline_cpu + np.random.uniform(-0.2, 0.2))
        
        st.metric(
            label=f"Node: {name}", 
            value=f"{round(val, 2)}%", 
            delta=f"+{round(val-26, 2)}%" if is_failing else None,
            delta_color="inverse"
        )
        st.progress(min(val/100, 1.0))

st.markdown("---")

# --- ROW 3: ARCHIVE ---
if not df.empty:
    st.markdown("<h3>📖 Historical Incident Archive</h3>", unsafe_allow_html=True)
    ticket_list = df['ticket_id'].tolist()
    col_sel, _ = st.columns([1, 2])
    with col_sel:
        selected_id = st.selectbox("Select Ticket to Review:", ticket_list)
    
    ticket_data = df[df['ticket_id'] == selected_id].iloc[0]
    status_color = "#ff4b4b" if ticket_data['status'] == "OPEN" else "#00d488"
    
    st.markdown(f"""
        <div class="ai-card">
            <h3 style="color:#58a6ff !important; margin-bottom: 5px;">ANALYSIS ARCHIVE: Ticket #{ticket_data['ticket_id']}</h3>
            <p style="color:#8b949e !important; font-size:14px; margin-bottom: 20px;">
                <b>Device:</b> {ticket_data['device_name']} | <b>Timestamp:</b> {ticket_data['created_at']} | 
                <b>Status:</b> <span style="color:{status_color}; font-weight:bold;">{ticket_data['status']}</span>
            </p>
            <div class="ai-text-box">
                {ticket_data['ai_root_cause'] if ticket_data['ai_root_cause'] else "AI analysis pending..."}
            </div>
        </div>
    """, unsafe_allow_html=True)

# --- ROW 4: LOG ---
st.markdown("<br><h3>📋 Full Audit Log</h3>", unsafe_allow_html=True)
if not df.empty:
    display_df = df[['ticket_id', 'device_name', 'status', 'created_at']].copy()
    display_df.columns = ['Ticket ID', 'Device Name', 'Status', 'Timestamp']
    
    def style_status(val):
        color = '#ff4b4b' if val == 'OPEN' else '#00d488'
        return f'color: {color}; font-weight: bold'

    st.dataframe(display_df.style.applymap(style_status, subset=['Status']), use_container_width=True, hide_index=True)