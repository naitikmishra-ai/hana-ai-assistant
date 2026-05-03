import os
from groq import Groq
client = Groq(api_key=os.getenv("GROQ_API_KEY"))
try:
    resp = client.chat.completions.create(
        model="groq/compound",
        messages=[{"role": "user", "content": "test"}],
        temperature=1, max_completion_tokens=100, top_p=1,
        compound_custom={"tools": {"enabled_tools": ["web_search", "visit_website"]}}
    )
    print(resp.choices[0].message.content)
except Exception as e:
    print(f"Error: {e}")
