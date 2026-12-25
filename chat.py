import os
from pathlib import Path

from sarvamai import SarvamAI

# Load .env into the environment. A value filled in there wins over an existing variable.
for line in Path(__file__).with_name(".env").read_text(encoding="utf-8-sig").splitlines():
    name, _, value = line.partition("=")
    if value.strip():
        os.environ[name.strip()] = value.strip()

client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])

response = client.chat.completions_v2(
    model="sarvam-105b-conversations",
    messages=[{"role": "user", "content": "What is the capital of India?"}],
)
print(response.choices[0].message.content)
