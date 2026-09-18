import os
from groq import Groq

# Configure Groq
client = Groq(
    api_key=os.environ.get("GROQ_API_KEY"),
)

# Text model used for reasoning/Q&A. Overridable via env so a deprecated
# model id doesn't require a code change.
TEXT_MODEL = os.environ.get("GROQ_TEXT_MODEL", "openai/gpt-oss-120b")

def generate_answer(question, context_chunks):
    context = "\n\n".join(context_chunks)

    prompt = f"""
    You are a helpful and conversational AI assistant.
    Your primary source of information is the provided Context from a YouTube video.
    Always prioritize the Context. If a "Video Title:" line is present in the
    Context, treat it as a confirmed fact about the video (e.g. what show,
    channel, or topic it is) -- do not hedge or guess when the title already
    answers the question directly.

    If the answer is found in the Context, answer using that information and
    be thorough: pull together everything relevant from the Context rather
    than a single terse sentence, and mention specific names, numbers, or
    details that appear in it.

    If the answer is NOT found in the Context, use your general knowledge to
    provide a helpful answer, but briefly mention that this information comes
    from outside the video.

    Do not say "I don't know" unless the question is completely nonsensical.

    Context:
    {context}

    Question:
    {question}
    """

    try:
        response = client.chat.completions.create(
            model=TEXT_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1
        )

        return response.choices[0].message.content
    except Exception as e:
        return f"Error gathering answer: {e}"
