import os

import httpx
import pandas as pd
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000")
ACCESS_LEVELS = ["public", "engineering", "admin"]

st.set_page_config(page_title="Sakura RAG", page_icon="🌸", layout="wide")
st.markdown(
    """
    <style>
    .block-container { max-width: 1320px; padding-top: 2.2rem; padding-bottom: 3rem; }
    [data-testid="stSidebar"] { border-right: 1px solid #f0dce0; }
    [data-testid="stChatMessage"] { border: 1px solid #f0e4e6; border-radius: 16px; }
    .sakura-mark { color: #ad4963; font-size: 0.8rem; font-weight: 700; letter-spacing: 0.12em; }
    .sakura-card-title { color: #78374a; font-weight: 700; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ----------------------------------------------------------------------------- API helpers
def api(method: str, path: str, **kwargs):
    headers = kwargs.pop("headers", {})
    if st.session_state.get("token"):
        headers["Authorization"] = f"Bearer {st.session_state['token']}"
    try:
        r = httpx.request(method, f"{API_URL}{path}", headers=headers, timeout=kwargs.pop("timeout", 30), **kwargs)
    except httpx.HTTPError as exc:
        st.error(f"Cannot reach API at {API_URL}: {exc}")
        st.stop()
    if r.status_code == 401 and st.session_state.get("token"):
        st.session_state.clear()
        st.warning("Session expired, please sign in again.")
        st.rerun()
    return r


def detail(r: httpx.Response) -> str:
    try:
        d = r.json().get("detail", r.text)
        return d if isinstance(d, str) else str(d)
    except Exception:
        return r.text


# ----------------------------------------------------------------------------- login
def login_view():
    _, center, _ = st.columns([0.7, 1, 0.7])
    with center:
        st.markdown('<p class="sakura-mark">PRIVATE COMPANY KNOWLEDGE</p>', unsafe_allow_html=True)
        st.title("🌸 Sakura RAG")
        st.caption("Grounded answers. Clear sources. Access that respects your role.")
        with st.container(border=True):
            st.subheader("Welcome back")
            with st.form("login"):
                username = st.text_input("Username")
                password = st.text_input("Password", type="password")
                submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)
    if submitted:
        r = httpx.post(f"{API_URL}/auth/login", data={"username": username, "password": password}, timeout=15)
        if r.status_code == 200:
            body = r.json()
            st.session_state.update(token=body["access_token"], role=body["role"], username=body["username"])
            st.rerun()
        elif r.status_code == 429:
            st.error("Too many attempts. Please wait a minute.")
        else:
            st.error("Incorrect username or password.")


if not st.session_state.get("token"):
    login_view()
    st.stop()

role = st.session_state["role"]
is_admin = role == "admin"

with st.sidebar:
    st.markdown("## 🌸 Sakura RAG")
    st.caption("Private company knowledge")
    st.write(f"**{st.session_state['username']}**")
    st.caption(f"Workspace role · `{role}`")
    if st.button("Sign out"):
        st.session_state.clear()
        st.rerun()
    ready = httpx.get(f"{API_URL}/health/ready", timeout=10)
    st.caption("System status")
    for name, state in ready.json().get("checks", {}).items():
        st.write(("🟢" if state == "ok" else "🔴") + f" {name}")

st.markdown('<p class="sakura-mark">ROLE-AWARE KNOWLEDGE WORKSPACE</p>', unsafe_allow_html=True)
st.title("Sakura RAG")
st.caption("Ask a question and explore the source passages your role is allowed to access.")
st.divider()


# ----------------------------------------------------------------------------- chat
def chat_tab():
    st.session_state.setdefault("messages", [])
    if not st.session_state["messages"]:
        st.subheader("What would you like to know?")
        st.caption("Answers are grounded in indexed company documents and include citations when available.")
        cards = st.columns(3)
        for column, title, description in zip(
            cards,
            ("🌸 Workplace policies", "🧩 Engineering projects", "🔒 Role-based access"),
            (
                "Find working hours, leave, holidays, and team structure.",
                "Explore project plans and fictional client proposals.",
                "Your role controls which source documents can be retrieved.",
            ),
        ):
            with column:
                with st.container(border=True):
                    st.markdown(f'<div class="sakura-card-title">{title}</div>', unsafe_allow_html=True)
                    st.caption(description)
    for m in st.session_state["messages"]:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("meta"):
                render_meta(m["meta"])

    question = st.chat_input("Ask about your policies…")
    if not question:
        return
    st.session_state["messages"].append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Searching documents and checking guardrails…"):
            r = api("POST", "/query", json={"question": question}, timeout=300)
        if r.status_code == 429:
            st.error("Rate limit reached. Please wait a moment.")
            return
        if r.status_code != 200:
            st.error(f"Request failed ({r.status_code}): {detail(r)}")
            return
        body = r.json()
        st.markdown(body["answer"])
        render_meta(body)
    st.session_state["messages"].append({"role": "assistant", "content": body["answer"], "meta": body})


def render_meta(body: dict):
    if body.get("guardrail_triggered"):
        st.warning(f"Guardrail: {body.get('guardrail_reason') or 'triggered'}")
    elif body.get("grounded"):
        st.caption("✅ Grounded in your accessible documents")
    else:
        st.caption("ℹ️ No supporting passage found")
    if body.get("citations"):
        with st.expander(f"Sources ({len(body['citations'])})"):
            for i, c in enumerate(body["citations"], start=1):
                where = f"p.{c['page']}" if c.get("page") else ""
                section = f" · {c['section']}" if c.get("section") else ""
                st.markdown(f"**[{i}] {c['title']}** (v{c['version']}, {c['access_level']}) {where}{section}")
                st.caption(c["snippet"])
    st.caption(f"request id: `{body.get('request_id', '-')}`")


# ----------------------------------------------------------------------------- admin
def upload_tab():
    st.subheader("Upload a document")
    docs = api("GET", "/documents").json()
    options = {"New document": None} | {f"{d['title']} (v{d['current_version']})": d["id"] for d in docs}
    with st.form("upload", clear_on_submit=True):
        file = st.file_uploader("File", type=["pdf", "docx", "html", "htm", "txt", "md"])
        target = st.selectbox("Upload as", list(options))
        level = st.selectbox("Access level", ACCESS_LEVELS, help="Who may retrieve content from this document")
        title = st.text_input("Title (optional)")
        department = st.text_input("Department (optional)")
        tags = st.text_input("Tags (comma separated)")
        effective = st.date_input("Effective date", value=None)
        go = st.form_submit_button("Upload & index")
    if go:
        if file is None:
            st.error("Choose a file first.")
            return
        data = {"access_level": level}
        if title:
            data["title"] = title
        if department:
            data["department"] = department
        if tags:
            data["tags"] = tags
        if effective:
            data["effective_date"] = effective.isoformat()
        if options[target]:
            data["document_id"] = options[target]
        r = api("POST", "/documents", files={"file": (file.name, file.getvalue())}, data=data, timeout=300)
        if r.status_code == 202:
            st.success(f"Accepted. Job `{r.json()['job_id']}` is processing — see the Jobs tab.")
        else:
            st.error(f"Upload failed ({r.status_code}): {detail(r)}")


def documents_tab():
    st.subheader("Documents")
    docs = api("GET", "/documents").json()
    if not docs:
        st.info("No documents yet.")
        return
    st.dataframe(
        pd.DataFrame(docs)[["title", "access_level", "department", "current_version", "status", "uploaded_by", "updated_at"]],
        hide_index=True,
    )
    chosen = st.selectbox("Manage document", [d["id"] for d in docs], format_func=lambda i: next(d["title"] for d in docs if d["id"] == i))
    doc = next(d for d in docs if d["id"] == chosen)
    c1, c2 = st.columns(2)
    with c1:
        new_level = st.selectbox("Access level", ACCESS_LEVELS, index=ACCESS_LEVELS.index(doc["access_level"]), key="lvl")
        if st.button("Apply access level") and new_level != doc["access_level"]:
            r = api("PATCH", f"/documents/{chosen}", json={"access_level": new_level})
            st.success("Updated") if r.status_code == 200 else st.error(detail(r))
            st.rerun()
    with c2:
        detail_r = api("GET", f"/documents/{chosen}").json()
        st.dataframe(pd.DataFrame(detail_r["versions"]), hide_index=True)
        if st.button("Delete document", type="primary"):
            r = api("DELETE", f"/documents/{chosen}")
            st.success("Deleted") if r.status_code == 204 else st.error(detail(r))
            st.rerun()


def jobs_tab():
    st.subheader("Ingestion jobs")
    if st.button("Refresh"):
        st.rerun()
    jobs = api("GET", "/jobs").json()
    if jobs:
        st.dataframe(pd.DataFrame(jobs)[["id", "document_id", "status", "attempts", "error", "created_at", "finished_at"]], hide_index=True)
    else:
        st.info("No jobs yet.")


def audit_tab():
    st.subheader("Audit log")
    action = st.selectbox("Action", ["", "query", "document_upload", "document_update", "document_delete", "login", "login_failed", "user_create"])
    rows = api("GET", "/audit", params={"action": action or None, "limit": 200}).json()
    if rows:
        df = pd.DataFrame(rows)
        df["details"] = df["details"].astype(str)
        st.dataframe(df[["ts", "username", "role", "action", "details", "request_id"]], hide_index=True)
    else:
        st.info("No entries.")


tabs = ["💬 Chat"] + (["📤 Upload", "📚 Documents", "⚙️ Jobs", "🧾 Audit"] if is_admin else [])
for tab, name in zip(st.tabs(tabs), tabs):
    with tab:
        if name.endswith("Chat"):
            chat_tab()
        elif name.endswith("Upload"):
            upload_tab()
        elif name.endswith("Documents"):
            documents_tab()
        elif name.endswith("Jobs"):
            jobs_tab()
        elif name.endswith("Audit"):
            audit_tab()
