"""Streamlit chat page for Ops Copilot.

Run: streamlit run ui/app.py  (or `make ui`). Start the API first with `make serve`.
"""

# In plain English: a small web page where an ops analyst types a question and reads the
# answer. Under each answer it shows what the answer cost, how long it took, which procedure
# passages it cited and which tools the agent called, so nothing about the answer is hidden.
# The page only calls the API; all the agent logic stays in the FastAPI service.
from __future__ import annotations

import json
import os

import streamlit as st

from ops_copilot.config import get_settings
from ops_copilot.n8n_client import ROUTE_LABELS, N8nClient, N8nError, TriageRun
from ops_copilot.ui_client import Answer, CopilotError, build_client

ui = get_settings().ui


# Streamlit re-runs this whole file on every click, so anything that must survive a click
# (the chat so far, the sidebar settings) lives in st.session_state.
def init_state() -> None:
    st.session_state.setdefault("messages", [])          # {"role", "content", "answer"}
    st.session_state.setdefault("pending_question", None)
    st.session_state.setdefault("use_mock", ui.use_mock_backend)
    # OPS_COPILOT_API_URL lets docker-compose point the page at the api container.
    st.session_state.setdefault("api_base_url", os.environ.get("OPS_COPILOT_API_URL", ui.api_base_url))
    st.session_state.setdefault("pending_flag", None)    # (txn_id, explain) for the n8n panel


# N8N_URL is where this page reaches n8n (http://n8n:5678 inside Docker); N8N_PUBLIC_URL is
# where your browser reaches it, for the "open in n8n" links.
def n8n_client() -> N8nClient:
    url = os.environ.get("N8N_URL", "http://localhost:5678")
    return N8nClient(url, os.environ.get("N8N_PUBLIC_URL", url), st.session_state.api_base_url)


# How a triage run from n8n appears in the chat: route, reasons, the alert n8n built, then the
# agent's explanation and a link to the run in n8n.
def render_triage(run: TriageRun, link: str) -> None:
    label = ROUTE_LABELS.get(run.route, run.route)
    box = st.error if run.route == "compliance_l2" else st.warning if run.route == "kyc_team" else st.info
    box(f"**n8n routed {run.txn_id} to {label}**" + (" (escalated to Compliance)" if run.escalate_to_compliance else ""))
    for reason in run.route_reasons:
        st.markdown(f"- {reason}")
    st.caption(f"Customer {run.customer_id} · SGD {run.amount_sgd:,.0f} {run.asset} · delivered via: {run.delivered_via}")
    if run.alert:
        with st.expander("Alert n8n built"):
            st.text(run.alert)
    if run.answer:
        st.markdown("**Ops Copilot explanation**")
        st.markdown(run.answer)
        if run.citations:
            with st.expander(f"Citations ({len(run.citations)})"):
                for c in run.citations:
                    st.markdown(f"- `{c}`")
    st.caption(f"US${run.cost_usd:.4f} · [Open this run in n8n]({link})")


def render_n8n_panel() -> None:
    st.subheader("Automation (n8n)")
    # The hosted demo runs the chat page and API only; n8n is part of the local Docker version.
    if os.environ.get("OPS_COPILOT_HOSTED"):
        st.info("This hosted copy runs the chat page only. The n8n automation runs in the local "
                "version (`./run.sh`); the README shows how it works.")
        return
    n8n = n8n_client()
    if not n8n.ready():
        st.info("n8n is not running. Start everything with `./run.sh` to use this panel.")
        return
    try:
        held = n8n.held_withdrawals()
    except N8nError as e:
        st.warning(f"Cannot list held withdrawals. {e}")
        return
    if not held:
        st.caption("No withdrawals are on hold.")
        return
    by_label = {w.label: w for w in held}
    labels = list(by_label)
    # Start on the main demo case when it is on hold.
    default = next((i for i, w in enumerate(held) if w.txn_id == "W-1042"), 0)
    choice = st.selectbox("Held withdrawal", labels, index=default,
                          help="What the monitoring system would send to n8n.")
    picked = by_label[choice]
    st.caption(f"Customer {picked.customer_id} · held for {', '.join(picked.hold_reasons) or 'no stated reason'}")
    explain = st.checkbox("Ask the agent to explain (calls Claude, about US$0.05)", value=True)
    if st.button("Flag to n8n", type="primary", use_container_width=True):
        st.session_state.pending_flag = (picked.txn_id, explain)
    st.caption(f"[Open n8n]({n8n.public_url}/workflow/{N8nClient.WORKFLOW_ID})")


# The line of numbers under an answer, then the expandable citations and tool calls.
def render_details(a: Answer) -> None:
    st.caption(
        f"{a.latency_ms / 1000:.1f} s · {a.rounds} round{'s' if a.rounds != 1 else ''} · {a.model} · "
        f"{a.input_tokens:,} in / {a.output_tokens:,} out tokens · {a.cache_hit_rate:.0%} from cache · "
        f"US${a.cost_usd:.4f}"
    )
    cited = a.citations or a.sources
    if cited:
        label = "Citations" if a.citations else "Sources searched"
        with st.expander(f"{label} ({len(cited)})"):
            for c in cited:
                st.markdown(f"- `{c}`")
    if a.tool_calls:
        with st.expander(f"Tool calls ({len(a.tool_calls)})"):
            for t in a.tool_calls:
                flag = " · :red[error]" if t.is_error else ""
                st.markdown(f"**`{t.name}`** · round {t.round}{flag}")
                # Leave out empty inputs so the arguments the agent actually used stand out.
                used = {k: v for k, v in t.input.items() if v not in (None, "", "none")}
                st.code(json.dumps(used, indent=2), language="json")


# Adds up every answer in this session, for the sidebar.
def session_totals() -> tuple[int, float]:
    answers = [m["answer"] for m in st.session_state.messages if m.get("answer")]
    runs = [m["triage"] for m in st.session_state.messages if m.get("triage")]
    return len(answers), sum(a.cost_usd for a in answers) + sum(r.cost_usd for r in runs)


def render_sidebar(health) -> None:
    with st.sidebar:
        st.subheader("API")
        st.toggle("Use mock backend", key="use_mock",
                  help="Shows the page without the API. Answers are placeholders labelled [MOCK].")
        # On the public copy, visitors must not point the server at other URLs.
        if not os.environ.get("OPS_COPILOT_HOSTED"):
            st.text_input("API base URL", key="api_base_url", disabled=st.session_state.use_mock)
        if st.session_state.use_mock:
            st.warning("Mock mode: answers are placeholders, not real.")
        elif not health.ok:
            st.error(f"API not reachable. Run `make serve`.\n\n{health.error}")
        elif not health.db_present:
            st.warning("API is up but data/ops.db is missing. Run `make data`.")
        else:
            st.success(f"API healthy · {health.agent_model} · {health.retrieval_backend} search")

        st.subheader("Try a question")
        for i, q in enumerate(ui.example_questions):
            if st.button(q, key=f"example_{i}", use_container_width=True):
                st.session_state.pending_question = q

        render_n8n_panel()

        st.subheader("This session")
        n, cost = session_totals()
        st.metric("Questions", n)
        st.metric("Cost", f"US${cost:.4f}")
        if st.button("Clear chat", use_container_width=True):
            st.session_state.messages = []
            st.rerun()


# Sends one held withdrawal to the n8n webhook and adds the result to the chat.
def flag_to_n8n(txn_id: str, explain: bool) -> None:
    st.session_state.pending_flag = None
    text = f"Flagged **{txn_id}** to n8n" + ("" if explain else " (routing only, no Claude call)")
    st.session_state.messages.append({"role": "user", "content": text, "answer": None})
    with st.chat_message("user"):
        st.markdown(text)
    n8n = n8n_client()
    with st.chat_message("assistant"):
        try:
            with st.spinner(f"n8n is triaging {txn_id}…"):
                run = n8n.flag(txn_id, explain)
        except N8nError as e:
            st.error(str(e))
            return
    st.session_state.messages.append({"role": "assistant", "content": "", "answer": None,
                                      "triage": run, "link": n8n.execution_link(run)})
    st.rerun()


def main() -> None:
    st.set_page_config(page_title="Payments Ops Copilot", page_icon=":material/support_agent:", layout="wide")
    init_state()
    client = build_client(st.session_state.api_base_url, ui.request_timeout_s, st.session_state.use_mock)
    render_sidebar(client.health())

    st.title("Payments Ops Copilot")
    st.caption("Payments-operations questions for HDX, answered from procedures and live data, with citations.")

    # Replay the conversation so far.
    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("answer"):
                if m["answer"].blocked:
                    st.info("The screening check declined this question.")
                render_details(m["answer"])
            if m.get("triage"):
                render_triage(m["triage"], m["link"])

    typed = st.chat_input("Ask about a withdrawal, a customer or a procedure")
    if st.session_state.pending_flag:
        flag_to_n8n(*st.session_state.pending_flag)
        return
    question = typed or st.session_state.pending_question
    st.session_state.pending_question = None
    if not question:
        return

    st.session_state.messages.append({"role": "user", "content": question, "answer": None})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        try:
            with st.spinner("Checking procedures and data…"):
                answer = client.ask(question)
        except CopilotError as e:
            st.error(str(e))
            return
    st.session_state.messages.append({"role": "assistant", "content": answer.answer, "answer": answer})
    st.rerun()  # redraw so the new answer and the sidebar totals appear together


main()
