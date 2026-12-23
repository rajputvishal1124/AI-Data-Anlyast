"""The screen: pick data, ask a question, see the answer next to the SQL behind it.

    streamlit run app.py
"""
import html
import json
import os
import re
import tempfile
import time
from functools import partial
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

import charts
from agent import Analyst, Answer, ModelError, ModelSettings, call_model, settings_from_env
from database import DuckDatabase, PostgresDatabase, QueryFailed, load_file
from suggestions import suggest

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")
MAX_QUESTIONS = int(os.getenv("MAX_QUESTIONS", "30"))
ALLOW_UPLOADS = os.getenv("ALLOW_UPLOADS", "true").lower() == "true"
SERVICES = {  # name: (address, model)
    "Google Gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-3.8-flash"),
    "Claude": ("https://api.anthropic.com/v1/", "claude-sonnet-5-5"),
    "OpenAI": ("", ""),
}
SHOP, UPLOAD, POSTGRES = "Online shop sales", "My own file", "My PostgreSQL database"

STYLE = """<style>
.block-container { max-width: 1180px; padding-top: 2.5rem; }
/* The header looks like old green-striped printer paper, with holes down both sides. */
.sheet { position: relative; padding: 32px 56px; border: 1px solid #C9DDCD; border-radius: 4px;
  background: repeating-linear-gradient(#fff 0 32px, #EDF6EF 32px 64px); }
.sheet::before, .sheet::after { content: ""; position: absolute; top: 0; bottom: 0; width: 28px;
  background: radial-gradient(circle at 14px 16px, #C9DDCD 4.5px, transparent 5px) 0 0 / 28px 32px; }
.sheet::before { left: 0; border-right: 1px dashed #C9DDCD; }
.sheet::after { right: 0; border-left: 1px dashed #C9DDCD; }
.sheet h1 { font-family: "Bricolage Grotesque", sans-serif; font-weight: 700; letter-spacing: -0.02em;
  font-size: clamp(1.9rem, 4.4vw, 3rem); line-height: 64px; margin: 0; padding: 0; color: #10261B; }
.sheet p { margin: 0; line-height: 32px; font-size: 1rem; color: #3B5546; }
.question { font-family: "Bricolage Grotesque", sans-serif; font-weight: 600; font-size: 1.5rem;
  line-height: 1.25; margin: 0; color: #10261B; text-wrap: balance; }
.summary { font-size: 1.05rem; line-height: 1.6; margin: 0; max-width: 62ch; }
.stop { border-left: 3px solid #C2410C; padding: 4px 0 4px 14px; }
hr { margin: 1rem 0 !important; }
@media (max-width: 640px) {
  .block-container { padding-top: 4.5rem; }
  .sheet { padding: 32px 40px; } .sheet h1 { line-height: 32px; padding-bottom: 0; } }
</style>"""


def text(css_class: str, words: str) -> None:
    """Show text safely: AI and file text is escaped, so it can't add links, images or code."""
    st.html(f'<p class="{css_class}">{html.escape(words)}</p>')


# ---------- data ----------

@st.cache_resource(show_spinner="Loading the shop data...")
def open_shop() -> DuckDatabase:
    path = Path(tempfile.mkdtemp()) / "shop.duckdb"
    load_file(ROOT / "data" / "online_retail.parquet", path, "sales")
    return DuckDatabase(path)


def open_upload(upload) -> DuckDatabase:
    """Each visitor's file stays in their own temporary folder."""
    if st.session_state.get("upload_id") != upload.file_id:
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        source = Path(folder.name) / ("upload" + Path(upload.name).suffix.lower())
        source.write_bytes(upload.getvalue())
        path = Path(folder.name) / "data.duckdb"
        load_file(source, path, Path(upload.name).stem)
        st.session_state.update(upload_id=upload.file_id, upload_folder=folder, upload_db=DuckDatabase(path))
    return st.session_state.upload_db


@st.cache_resource(show_spinner="Connecting to your database...")
def open_postgres(url: str) -> PostgresDatabase:
    return PostgresDatabase(url)


def choose_data():
    """The sidebar. Returns (source name, database or None, business rules)."""
    with st.sidebar:
        st.subheader("Data")
        sources = [SHOP] + [UPLOAD] * ALLOW_UPLOADS + [POSTGRES] * bool(os.getenv("DATABASE_URL"))
        source = st.radio("Data", sources, label_visibility="collapsed") if len(sources) > 1 else SHOP
        db, key = None, source
        try:
            if source == SHOP:
                db = open_shop()
            elif source == POSTGRES:
                db = open_postgres(os.environ["DATABASE_URL"])
            else:
                upload = st.file_uploader("CSV or Excel file, up to 100 MB", type=["csv", "xlsx"])
                if upload:
                    db, key = open_upload(upload), upload.file_id
        except Exception as error:  # a bad file or address should not crash the page
            st.error(f"Couldn't open this data. {error}")

        # New data means a new conversation.
        if st.session_state.get("data_key") != key:
            st.session_state.update(data_key=key, turns=[], tables=None, examples=None)
        if db is None:
            return source, None, ""
        if st.session_state.tables is None:
            st.session_state.tables = db.tables()

        for table in st.session_state.tables:
            with st.expander(f"{table.name} · {table.row_count:,} rows"):
                st.dataframe(pd.DataFrame(table.columns, columns=["Column", "Type"]), hide_index=True)

        st.subheader("Business rules")
        start = (ROOT / "business_rules.md").read_text(encoding="utf-8") if source == SHOP else ""
        rules = st.text_area(
            "Tell the AI what your words and columns mean", start, height=220, key=f"rules_{key}",
            placeholder="Example: Revenue = quantity x price. Leave out rows where status is 'refunded'.",
        )
        if ai_settings():
            st.caption(
                "The AI service sees column names, 5 sample rows, these rules, and up to 30 result rows per answer. "
                "The rest of your data stays here."
            )
            if st.button("Change AI key"):
                st.session_state.change_key = True
        return source, db, rules


# ---------- AI key ----------

def ai_settings() -> ModelSettings | None:
    """A key typed into the app is kept for this visitor only. Otherwise use the one in .env."""
    return st.session_state.get("ai") or settings_from_env()


def on_this_computer() -> bool:
    """start.bat runs the app for this computer only. Then it's safe to offer saving the key."""
    return st.get_option("server.address") in ("localhost", "127.0.0.1")


def save_to_env(settings: ModelSettings) -> None:
    path = ROOT / ".env"
    lines = (path if path.exists() else ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for name, value in (("AI_API_KEY", settings.key), ("AI_BASE_URL", settings.base_url), ("AI_MODEL", settings.model)):
        spot = next((i for i, line in enumerate(lines) if re.match(rf"\s*{name}\s*=", line)), None)
        if spot is None:
            lines.append(f"{name}={value}")
        else:
            lines[spot] = f"{name}={value}"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def connect_ai(is_open: bool) -> None:
    with st.expander("**Connect an AI to ask anything in your own words**", expanded=is_open):
        first, second, third = st.columns(3)
        service = first.selectbox("AI service", list(SERVICES))
        base_url, usual_model = SERVICES[service]
        model = second.text_input("Model", usual_model, key=f"model_{service}", placeholder="Your model's name")
        key = third.text_input("API key", type="password", key="typed_key", autocomplete="off")
        remember = on_this_computer() and st.checkbox("Remember it on this computer (saves it in the .env file)", value=True)
        if st.button("Connect", type="primary"):
            settings = ModelSettings(key.strip(), model.strip(), base_url)
            if not settings.key or not settings.model:
                st.error("Fill in both the model and the key.")
                return
            try:
                with st.spinner("Checking the key..."):
                    call_model(settings, "Reply with the word OK.", "Are you there?")
            except ModelError as error:
                st.error(str(error))
                return
            if remember:
                save_to_env(settings)
            st.session_state.update(ai=settings, change_key=False)
            st.rerun()


# ---------- answers ----------

def show_table(table: pd.DataFrame) -> None:
    formats = {}
    for name in table.columns:
        if pd.api.types.is_numeric_dtype(table[name]):
            plain = charts.is_id(name) or name == "year"
            formats[name] = st.column_config.NumberColumn(charts.label(name), format="%d" if plain else "localized")
        else:
            formats[name] = st.column_config.Column(charts.label(name))
    striped = table.style.apply(
        lambda row: ["background-color: #EDF6EF" if row.name % 2 else ""] * len(row), axis=1
    )
    st.dataframe(striped, hide_index=True, column_config=formats, height=min(38 + 35 * len(table), 388))


def show_result(table: pd.DataFrame, key: str) -> None:
    if table.shape == (1, 1):
        value = table.iloc[0, 0]
        number = isinstance(value, (int, float)) or hasattr(value, "dtype")
        shown = f"{value:,.2f}".removesuffix(".00") if number and pd.notna(value) else str(value)
        name = str(table.columns[0])
        if "percent" in name or name.endswith(("_pct", "_rate")):
            shown += "%"
        st.metric(charts.label(name), shown)
        return
    figure = charts.draw(table)
    if figure is None:
        show_table(table)
        return
    st.plotly_chart(figure, theme=None, key=f"chart_{key}", config={"displayModeBar": False})
    with st.expander(f"See the {len(table)} rows"):
        show_table(table)


def show_turn(number: int, answer: Answer, saved: bool) -> None:
    st.divider()
    text("question", answer.question)
    left, right = st.columns([4, 3], gap="large")
    with left:
        if answer.status == "ok":
            if answer.message:
                text("summary", answer.message)
            if answer.table.empty:
                if not answer.message:
                    text("summary", "The query ran, but no rows matched.")
            else:
                show_result(answer.table, str(number))
            if answer.was_cut:
                st.caption(f"Only the first {len(answer.table):,} rows are shown.")
        else:
            title = {"no_data": "The data can't answer this.", "blocked": "Blocked for safety.", "failed": "No answer."}
            text("summary stop", f"{title[answer.status]} {answer.message}")
    with right:
        if answer.sql:
            st.markdown("**The working**")
            st.code(answer.sql, language="sql", wrap_lines=True)
            if saved:
                st.caption("Ready-made question: no AI was used to answer it. This SQL ran on the data just now.")
            elif answer.status == "blocked":
                st.caption("This query was never run.")
            else:
                fixes = len(answer.errors)
                fixed = f" · fixed itself {fixes} time{'s' * (fixes > 1)}" if fixes and answer.status == "ok" else ""
                st.caption(f"Written by AI, checked, then run · {answer.seconds:.1f} seconds{fixed}")
        if answer.errors:
            with st.expander("Errors along the way"):
                for error in answer.errors:
                    st.code(error, language=None, wrap_lines=True)


def run_saved(db, example: dict) -> Answer:
    started = time.time()
    result = db.run(example["sql"])
    return Answer(example["question"], "ok", "", example["sql"], result.table, result.was_cut, seconds=time.time() - started)


def main() -> None:
    st.set_page_config(page_title="AI Data Analyst", page_icon="📊", layout="wide")
    st.html(STYLE)
    source, db, rules = choose_data()

    about = {
        SHOP: "Two years of real sales from a UK online gift shop.",
        UPLOAD: "Ask questions about your own file.",
        POSTGRES: "Ask questions about your own database. It is opened read-only.",
    }[source]
    st.html(f'<div class="sheet"><h1>Ask the data. Check the working.</h1><p>{about}</p></div>')
    if db is None:
        st.info("Add a CSV or Excel file in the sidebar to start.")
        return

    turns = st.session_state.turns
    settings = ai_settings()
    asked = st.session_state.get("asked", 0)
    used_up = settings is not None and asked >= MAX_QUESTIONS

    if st.session_state.get("examples") is None:
        st.session_state.examples = (
            json.loads((ROOT / "examples.json").read_text(encoding="utf-8")) if source == SHOP
            else suggest(db, max(st.session_state.tables, key=lambda t: t.row_count)) if st.session_state.tables
            else []
        )

    question = None
    if settings:
        with st.container():
            question = st.chat_input("Ask a question in plain English", disabled=used_up, max_chars=500)
        if used_up:
            st.warning(f"You've used all {MAX_QUESTIONS} questions for this visit.")

    example = None
    if st.session_state.examples:
        if not settings:
            st.markdown("**Click a question to start.** These work without an AI key.")
        with st.container(horizontal=True):
            for item in st.session_state.examples:
                if st.button(item["question"], disabled=used_up):
                    example = item
    if not settings or st.session_state.get("change_key"):
        connect_ai(is_open=bool(settings) or not (turns or example))

    if example and not settings:
        try:
            turns.append((run_saved(db, example), True))
        except QueryFailed as error:
            turns.append((Answer(example["question"], "failed", "This question didn't work on your data.", example["sql"], errors=[str(error)]), True))
    elif question or example:
        with st.spinner("Writing the SQL, checking it, and running it..."):
            try:
                analyst = Analyst(db, rules, partial(call_model, settings))
                history = [answer for answer, _ in turns]
                turns.append((analyst.ask(question or example["question"], history), False))
                st.session_state.asked = asked + 1
            except ModelError as error:
                st.error(str(error))

    for number in range(len(turns) - 1, -1, -1):  # newest first
        show_turn(number, *turns[number])


main()
