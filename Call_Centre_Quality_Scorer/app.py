import json
import os
import re
from pathlib import Path

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

try:
    from groq import Groq
except ImportError:
    Groq = None


BASE_DIR = Path(__file__).resolve().parent
REQUIRED_COLUMNS = [
    "call_id",
    "agent_id",
    "call_date",
    "duration_sec",
    "transcript",
    "resolved",
]
CHECKLIST_ITEMS = ["greeting", "verification", "empathy", "resolution", "closing"]
CHECKLIST_LABELS = {
    "greeting": "Greeting",
    "verification": "Verification",
    "empathy": "Empathy",
    "resolution": "Resolution",
    "closing": "Closing",
}

st.set_page_config(
    page_title="Call Centre Transcript Quality Scorer",
    page_icon=":telephone_receiver:",
    layout="wide",
)


def read_prompt(filename):
    path = BASE_DIR / "prompts" / filename
    return path.read_text(encoding="utf-8")


def get_api_key():
    load_dotenv(dotenv_path=BASE_DIR / ".env")
    api_key = os.getenv("GROQ_API_KEY")
    if api_key and api_key.strip():
        return api_key.strip()

    try:
        secret_key = st.secrets.get("GROQ_API_KEY")
    except Exception:
        secret_key = None
    return secret_key.strip() if isinstance(secret_key, str) and secret_key.strip() else None


def mask_pii(text):
    masked = str(text)
    masked = re.sub(
        r"\b(?:\d[ -]?){13,19}\b",
        "[REDACTED_CARD]",
        masked,
    )
    masked = re.sub(
        r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{2,4}\)?[-.\s]?)?\d{3,4}[-.\s]?\d{4}\b",
        "[REDACTED_PHONE]",
        masked,
    )
    masked = re.sub(
        r"\b\d{1,5}\s+[A-Za-z0-9][A-Za-z.-]*(?:\s+[A-Za-z0-9][A-Za-z.-]*){1,5}\s+(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Boulevard|Blvd)\b",
        "[REDACTED_ADDRESS]",
        masked,
        flags=re.IGNORECASE,
    )
    return masked


def groq_error_message(error):
    message = str(error)
    low = message.lower()
    status_code = getattr(error, "status_code", None)
    if status_code == 401 or "401" in low or "authentication" in low or "api key" in low:
        return "Groq authentication failed. Check GROQ_API_KEY."
    if status_code == 403 or "403" in low or "permission" in low or "forbidden" in low:
        return "Groq denied access. Check that this account can use the selected model."
    if status_code == 404 or "404" in low or "model_not_found" in low:
        return "Groq could not find or enable the selected model. Choose a model available to your account."
    if status_code == 429 or "429" in low or "rate limit" in low:
        return "Groq rate limit reached. Wait briefly and try again."
    if "connection" in low or "timeout" in low:
        return "Could not connect to Groq. Check your internet connection."
    if status_code == 400 or "400" in low:
        return "Groq rejected the request. Check the selected model and request settings."
    return "Groq request failed. Check the API key, selected model, and Groq service status."


def call_groq(api_key, model, prompt):
    if Groq is None:
        raise RuntimeError("Groq Python SDK is not installed.")
    client = Groq(api_key=api_key)
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
    )
    content = getattr(response.choices[0].message, "content", "")
    if not content or not str(content).strip():
        raise RuntimeError("Groq returned an empty response.")
    return str(content).strip()


def extract_json(text):
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


def validate_checklist(raw_data, original_transcript, masked_transcript):
    if not isinstance(raw_data, dict):
        raise ValueError("Checklist JSON must be an object.")

    validated = {}
    rejected_items = []
    for item in CHECKLIST_ITEMS:
        entry = raw_data.get(item)
        if not isinstance(entry, dict):
            entry = {}
        score = entry.get("score")
        quote = entry.get("quote")

        if score not in ("Yes", "No"):
            score = "No"
        quote = quote.strip() if isinstance(quote, str) else ""
        quote_is_exact = bool(
            quote
            and (
                quote in original_transcript
                or quote in masked_transcript
            )
        )

        if score == "Yes" and not quote_is_exact:
            score = "No"
            rejected_items.append(CHECKLIST_LABELS[item])

        validated[item] = {
            "score": score,
            "quote": quote if quote_is_exact else "",
        }

    return validated, rejected_items


def summarise_call(api_key, model, masked_transcript):
    prompt_template = read_prompt("summary_prompt.txt")
    prompt = prompt_template.replace("{masked_transcript}", masked_transcript)
    return call_groq(api_key, model, prompt)


def checklist_call(api_key, model, original_transcript, masked_transcript):
    prompt_template = read_prompt("checklist_prompt.txt")
    prompt = prompt_template.replace("{masked_transcript}", masked_transcript)
    response = call_groq(api_key, model, prompt)
    raw = extract_json(response)
    return validate_checklist(raw, original_transcript, masked_transcript)


def coaching_call(api_key, model, masked_transcript, checklist):
    prompt_template = read_prompt("coaching_prompt.txt")
    prompt = (
        prompt_template
        .replace("{masked_transcript}", masked_transcript)
        .replace("{checklist_json}", json.dumps(checklist, ensure_ascii=False))
    )
    return call_groq(api_key, model, prompt).strip()


def validate_csv(source):
    try:
        df = pd.read_csv(source)
    except pd.errors.EmptyDataError:
        return None, "The CSV file is empty."
    except Exception as error:
        return None, f"Invalid CSV formatting: {error}"

    if df.empty:
        return None, "The CSV file contains no records."

    missing = [column for column in REQUIRED_COLUMNS if column not in df.columns]
    if missing:
        return None, f"Missing required columns: {', '.join(missing)}"

    if df["transcript"].isna().all():
        return None, "The transcript column has no valid values."

    df = df.dropna(subset=["transcript"])
    df["transcript"] = df["transcript"].astype(str).str.strip()
    df = df[df["transcript"] != ""]
    if df.empty:
        return None, "No records remain after removing missing transcripts."

    df["call_id"] = df["call_id"].fillna("").astype(str)
    df["agent_id"] = df["agent_id"].fillna("Unknown").astype(str)
    df["duration_sec"] = pd.to_numeric(df["duration_sec"], errors="coerce").fillna(0)
    df["duration_sec"] = df["duration_sec"].clip(lower=0)
    df["resolved"] = df["resolved"].fillna("No").astype(str).str.strip().str.title()
    df["resolved"] = df["resolved"].where(df["resolved"].isin(["Yes", "No"]), "No")
    df["call_date"] = pd.to_datetime(df["call_date"], errors="coerce")
    df = df[df["call_id"] != ""]
    if df.empty:
        return None, "No records are available after validation."
    return df, None


st.title("Call Centre Transcript Quality Scorer")
st.caption("AI-Powered Customer Service Quality Analysis")
st.info(
    "AI-generated scores support coaching and improvement only. "
    "They should not be used as final evidence for disciplinary decisions."
)

st.sidebar.header("Groq configuration")
model = st.sidebar.text_input(
    "Groq model",
    value="openai/gpt-oss-120b",
    help="Use a model available to your Groq account.",
)

api_key = get_api_key()
if not api_key:
    st.error("Missing GROQ_API_KEY. Add it to the .env file beside app.py or configure Streamlit secrets.")

st.header("CSV upload")
uploaded_file = st.file_uploader("Upload a customer call transcript CSV", type=["csv"])

if uploaded_file is not None:
    df, error = validate_csv(uploaded_file)
    st.success(f"Uploaded file: {uploaded_file.name}")
else:
    st.caption("No file uploaded. Showing the included sample dataset.")
    df, error = validate_csv(BASE_DIR / "data" / "call_transcripts.csv")

if error:
    st.error(error)
    st.stop()

st.subheader("Dataset preview")
st.dataframe(df.head(20), use_container_width=True)

total_calls = len(df)
total_agents = df["agent_id"].nunique()
average_duration = df["duration_sec"].mean()
overall_resolution_rate = (df["resolved"] == "Yes").mean() * 100

st.header("Overall performance metrics")
metric_columns = st.columns(5)
metric_columns[0].metric("Total calls", f"{total_calls}")
metric_columns[1].metric("Total agents", f"{total_agents}")
metric_columns[2].metric("Average call duration", f"{average_duration:.1f} sec")
metric_columns[3].metric("Resolution rate", f"{overall_resolution_rate:.1f}%")

if "quality_score" not in st.session_state:
    st.session_state["quality_score"] = {}

quality_lookup = st.session_state["quality_score"]
analysed_scores = [
    score
    for call_id, score in quality_lookup.items()
    if str(call_id) in df["call_id"].astype(str).tolist()
]
average_quality_score = (
    sum(analysed_scores) / len(analysed_scores)
    if analysed_scores
    else 0.0
)
metric_columns[4].metric("Average quality score", f"{average_quality_score:.1f}")

st.header("Agent-level quality dashboard")
agent_ids = ["All agents"] + sorted(df["agent_id"].dropna().unique().tolist())
selected_agent = st.selectbox("Filter by agent ID", agent_ids)
filtered_df = df if selected_agent == "All agents" else df[df["agent_id"] == selected_agent]

quality_lookup = st.session_state["quality_score"]
filtered_df = filtered_df.copy()
filtered_df["quality_score"] = filtered_df["call_id"].map(
    lambda call_id: quality_lookup.get(call_id, 0)
)

agent_dashboard = (
    filtered_df.groupby("agent_id", dropna=False)
    .agg(
        total_calls=("call_id", "count"),
        average_duration=("duration_sec", "mean"),
        resolved_calls=("resolved", lambda values: (values == "Yes").sum()),
        average_quality_score=("quality_score", "mean"),
    )
    .reset_index()
)
agent_dashboard["resolution_rate"] = (
    agent_dashboard["resolved_calls"] / agent_dashboard["total_calls"] * 100
)
agent_dashboard = agent_dashboard.rename(
    columns={
        "agent_id": "Agent ID",
        "total_calls": "Total calls handled",
        "average_duration": "Average call duration",
        "resolution_rate": "Resolution rate",
        "average_quality_score": "Average quality score",
    }
)
agent_dashboard["Average call duration"] = agent_dashboard["Average call duration"].round(1)
agent_dashboard["Resolution rate"] = agent_dashboard["Resolution rate"].round(1)
agent_dashboard["Average quality score"] = agent_dashboard["Average quality score"].round(1)
st.dataframe(
    agent_dashboard[
        [
            "Agent ID",
            "Total calls handled",
            "Average call duration",
            "Resolution rate",
            "Average quality score",
        ]
    ],
    use_container_width=True,
)

st.header("Individual call analysis")
call_ids = filtered_df["call_id"].dropna().astype(str).tolist()
if not call_ids:
    st.warning("No call IDs are available for the selected agent.")
else:
    selected_call = st.selectbox("Select call ID", call_ids)
    call_row = filtered_df.loc[filtered_df["call_id"].astype(str) == str(selected_call)].iloc[0]

    call_information = pd.DataFrame(
        {
            "Field": ["Call ID", "Agent ID", "Call date", "Duration", "Resolution"],
            "Value": [
                str(call_row["call_id"]),
                str(call_row["agent_id"]),
                call_row["call_date"].strftime("%Y-%m-%d")
                if pd.notna(call_row["call_date"])
                else "Unknown",
                f"{float(call_row['duration_sec']):.0f} seconds",
                str(call_row["resolved"]),
            ],
        }
    )
    st.subheader("Call information")
    st.dataframe(call_information, use_container_width=True, hide_index=True)

    original_transcript = str(call_row["transcript"])
    masked_transcript = mask_pii(original_transcript)

    if st.button("Analyse selected call", type="primary"):
        if not api_key:
            st.error("Missing GROQ_API_KEY. Add it before running AI analysis.")
        else:
            progress = st.status("Running AI analysis...", expanded=True)
            try:
                progress.write("Generating call summary...")
                summary = summarise_call(api_key, model, masked_transcript)

                progress.write("Evaluating the five-item checklist...")
                validated_checklist, rejected_items = checklist_call(
                    api_key, model, original_transcript, masked_transcript
                )

                progress.write("Generating a coaching tip...")
                coaching_tip = coaching_call(
                    api_key, model, masked_transcript, validated_checklist
                )

                quality_score = sum(
                    20
                    for item in CHECKLIST_ITEMS
                    if validated_checklist[item]["score"] == "Yes"
                )
                st.session_state["quality_score"][str(call_row["call_id"])] = quality_score
                progress.update(label="Analysis complete", state="complete")

                st.session_state["analysis"] = {
                    "call_id": str(call_row["call_id"]),
                    "summary": summary,
                    "checklist": validated_checklist,
                    "coaching_tip": coaching_tip,
                    "quality_score": quality_score,
                    "rejected_items": rejected_items,
                }
            except json.JSONDecodeError:
                progress.update(label="Analysis failed", state="error")
                st.error("Invalid AI JSON response. The checklist could not be validated.")
            except ValueError as error:
                progress.update(label="Analysis failed", state="error")
                st.error(f"Invalid checklist response: {error}")
            except RuntimeError as error:
                progress.update(label="Analysis failed", state="error")
                st.error(str(error))
            except Exception as error:
                progress.update(label="Analysis failed", state="error")
                st.error(groq_error_message(error))

    analysis = st.session_state.get("analysis")
    if analysis and analysis["call_id"] == str(selected_call):
        st.subheader("Three-point summary")
        st.markdown(analysis["summary"])

        st.subheader("Five-item quality checklist")
        checklist = analysis["checklist"]
        for item in CHECKLIST_ITEMS:
            result = checklist[item]
            score = result["score"]
            quote = result["quote"]
            indicator = "PASS" if score == "Yes" else "FAIL"
            st.markdown(
                f"**{CHECKLIST_LABELS[item]} — {indicator}**  "
                f"Supporting quotation: “{quote if quote else 'No valid exact quotation'}”"
            )

        if analysis["rejected_items"]:
            st.warning(
                "Python rejected unverified Yes scores for: "
                + ", ".join(analysis["rejected_items"])
            )

        score_columns = st.columns(2)
        score_columns[0].metric("Validated quality score", f"{analysis['quality_score']} / 100")
        score_columns[1].metric("Resolution status", str(call_row["resolved"]))

        st.subheader("Coaching tip")
        st.write(analysis["coaching_tip"])

st.divider()
st.subheader("Responsible AI limitations")
st.caption(
    "Transcripts are masked for card numbers, phone numbers and physical addresses before "
    "being sent to Groq. AI results may be incomplete or incorrect, especially for crosstalk "
    "or missing speaker labels. Use results for coaching, not final disciplinary decisions."
)
