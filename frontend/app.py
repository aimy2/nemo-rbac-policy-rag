import os
import requests
import streamlit as st

API_URL = os.getenv("POLICYGUARD_API_URL", "http://localhost:8000")

st.set_page_config(
    page_title="PolicyGuard RAG | Enterprise AI Governance",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
        /* Soft rose-blush canvas with subtle pista aura */
        .stApp {
            background:
                radial-gradient(circle at 8% 6%, rgba(182, 214, 198, 0.42) 0%, transparent 38%),
                radial-gradient(circle at 92% 12%, rgba(244, 194, 210, 0.48) 0%, transparent 42%),
                linear-gradient(180deg, #fdf5f7 0%, #f9ebf0 100%);
            color: #2c1d24;
        }

        /* Sidebar in creamy rose-pista */
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #f8e7ed 0%, #eef5f0 100%);
            border-right: 1px solid rgba(78, 124, 106, 0.18);
        }
        [data-testid="stSidebar"] * {
            color: #2c1d24;
        }

        /* Hero card */
        .hero-card {
            background: rgba(255, 250, 252, 0.88);
            backdrop-filter: blur(8px);
            border: 1px solid rgba(196, 138, 161, 0.32);
            border-left: 5px solid #5d8a76;
            border-radius: 18px;
            padding: 20px 24px;
            margin-bottom: 16px;
            box-shadow: 0 10px 28px rgba(92, 52, 70, 0.06);
        }
        .hero-title {
            font-size: 1.6rem;
            font-weight: 750;
            letter-spacing: -0.02em;
            margin: 0 0 4px 0;
            color: #2c1d24;
        }
        .hero-sub {
            font-size: 0.94rem;
            color: #6b4f5c;
            margin: 0;
        }
        .badge-row {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            margin-top: 14px;
        }
        .badge {
            font-size: 0.76rem;
            font-weight: 600;
            padding: 4px 11px;
            border-radius: 999px;
            background: #f6dce5;
            border: 1px solid #dfaec0;
            color: #5a2d40;
        }
        .badge.pista {
            background: #e1f0e8;
            border: 1px solid #9ec7b2;
            color: #275342;
        }

        /* Metric cards */
        [data-testid="stMetric"] {
            background: rgba(255, 252, 253, 0.86);
            border: 1px solid rgba(196, 138, 161, 0.28);
            border-radius: 14px;
            padding: 12px 16px;
            box-shadow: 0 6px 18px rgba(92, 52, 70, 0.04);
        }
        [data-testid="stMetricLabel"] {
            color: #6f5360 !important;
        }
        [data-testid="stMetricValue"] {
            color: #2c1d24 !important;
        }

        /* Primary button -> pista sage */
        .stButton > button[kind="primary"] {
            background: linear-gradient(135deg, #5d8a76 0%, #46705d 100%);
            color: #ffffff;
            border: none;
            border-radius: 11px;
            font-weight: 600;
            box-shadow: 0 6px 16px rgba(70, 112, 93, 0.22);
        }
        .stButton > button[kind="primary"]:hover {
            background: linear-gradient(135deg, #4f7966 0%, #3a5f4f 100%);
            color: #ffffff;
        }

        /* Secondary button -> soft blush */
        .stButton > button[kind="secondary"] {
            background: #fff7f9;
            color: #4a2a38;
            border: 1px solid #dfb4c4;
            border-radius: 11px;
            font-weight: 600;
        }

        /* Chat bubbles */
        [data-testid="stChatMessage"] {
            background: rgba(255, 252, 253, 0.82);
            border: 1px solid rgba(196, 138, 161, 0.24);
            border-radius: 16px;
            padding: 10px 14px;
            margin-bottom: 10px;
        }

        /* Guardrail refusal banner */
        .guardrail-banner {
            background: #fce8ee;
            border: 1px solid #e39bb1;
            border-left: 4px solid #b84a6b;
            border-radius: 12px;
            padding: 12px 15px;
            color: #5b1d31;
            margin: 6px 0 10px 0;
            font-size: 0.92rem;
        }

        /* Citation cards */
        .cite-card {
            background: #f5faf7;
            border: 1px solid #b9d8c8;
            border-radius: 12px;
            padding: 10px 13px;
            margin-bottom: 8px;
            font-size: 0.86rem;
            color: #2c1d24;
        }
        .tier-pill {
            display: inline-block;
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            padding: 2px 9px;
            border-radius: 999px;
            margin-right: 7px;
            background: #f4d6e0;
            color: #672d44;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

if "messages" not in st.session_state:
    st.session_state.messages = []


def check_health() -> dict | None:
    try:
        r = requests.get(f"{API_URL}/health", timeout=3)
        if r.ok:
            return r.json()
    except requests.RequestException:
        return None
    return None


role_tiers = {
    "public": ["public"],
    "engineering": ["public", "engineering"],
    "admin": ["public", "engineering", "admin"],
}

with st.sidebar:
    st.markdown("### Governance Controls")
    role = st.selectbox(
        "Active User Role (RBAC)",
        ["public", "engineering", "admin"],
        index=0,
        help="Simulated session role; in production this maps to SSO/JWT claims.",
    )
    st.caption(f"Allowed tiers: `{', '.join(role_tiers[role])}`")

    st.divider()
    st.markdown("### Knowledge Base")
    if st.button("Index Local PDFs (RBAC)", use_container_width=True, type="primary"):
        with st.spinner("Chunking & indexing role-tiered PDFs..."):
            try:
                res = requests.post(f"{API_URL}/ingest", timeout=180)
                if res.ok:
                    st.success("Indexed successfully.")
                    st.json(res.json())
                else:
                    st.error(f"Ingest failed ({res.status_code}): {res.text}")
            except requests.RequestException as exc:
                st.error(f"Backend unreachable: {exc}")

    if st.button("Clear Chat", use_container_width=True, type="secondary"):
        st.session_state.messages = []
        st.rerun()

    st.divider()
    st.caption("Model: Ollama `gemma4:e4b`  •  Guardrails: NeMo")

health = check_health()
api_cls = "badge pista" if health else "badge"
api_text = "API: Online" if health else "API: Offline"

st.markdown(
    f"""
    <div class="hero-card">
        <div class="hero-title">PolicyGuard RAG</div>
        <p class="hero-sub">Role-filtered retrieval, verified page citations, and NeMo Guardrails on local Ollama.</p>
        <div class="badge-row">
            <span class="{api_cls}">{api_text}</span>
            <span class="badge">Role: {role.upper()}</span>
            <span class="badge pista">100% Local Inference</span>
            <span class="badge">Docker Ready</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

m1, m2, m3 = st.columns(3)
m1.metric("Active Role", role.upper())
m2.metric("Accessible Tiers", str(len(role_tiers[role])))
m3.metric("Turns in Session", str(len(st.session_state.messages) // 2))

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        if msg.get("blocked"):
            st.markdown(
                f'<div class="guardrail-banner"><strong>NeMo Guardrails Blocked:</strong> {msg["content"]}</div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(msg["content"])

        sources = msg.get("sources") or []
        if sources:
            with st.expander(f"Verified Sources ({len(sources)})", expanded=False):
                for s in sources:
                    tier = s.get("access_level", "unknown")
                    fname = s.get("source", s.get("file", "document.pdf"))
                    page = s.get("page", "?")
                    snippet = s.get("snippet", "")
                    st.markdown(
                        f'<div class="cite-card"><span class="tier-pill">{tier}</span><strong>{fname}</strong> · Page {page}<br><span style="color:#52665c;">{snippet}</span></div>',
                        unsafe_allow_html=True,
                    )

prompt = st.chat_input("Ask a governance, risk, or policy question...")
if prompt:
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Checking guardrails & retrieving authorized chunks..."):
            try:
                res = requests.post(
                    f"{API_URL}/query",
                    json={"question": prompt, "role": role},
                    timeout=180,
                )
                if res.ok:
                    data = res.json()
                    answer = data.get("answer", "")
                    blocked = bool(data.get("blocked", False))
                    sources = data.get("sources", [])

                    if blocked:
                        st.markdown(
                            f'<div class="guardrail-banner"><strong>NeMo Guardrails Blocked:</strong> {answer}</div>',
                            unsafe_allow_html=True,
                        )
                    else:
                        st.markdown(answer)

                    if sources:
                        with st.expander(f"Verified Sources ({len(sources)})", expanded=True):
                            for s in sources:
                                tier = s.get("access_level", "unknown")
                                fname = s.get("source", s.get("file", "document.pdf"))
                                page = s.get("page", "?")
                                snippet = s.get("snippet", "")
                                st.markdown(
                                    f'<div class="cite-card"><span class="tier-pill">{tier}</span><strong>{fname}</strong> · Page {page}<br><span style="color:#52665c;">{snippet}</span></div>',
                                    unsafe_allow_html=True,
                                )

                    st.session_state.messages.append(
                        {
                            "role": "assistant",
                            "content": answer,
                            "blocked": blocked,
                            "sources": sources,
                        }
                    )
                else:
                    err = f"Query failed ({res.status_code}): {res.text}"
                    st.error(err)
                    st.session_state.messages.append({"role": "assistant", "content": err})
            except requests.RequestException as exc:
                err = f"Could not reach backend at {API_URL}: {exc}"
                st.error(err)
                st.session_state.messages.append({"role": "assistant", "content": err})