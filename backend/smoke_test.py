import os
import sys

from sqlalchemy import text

from .db import _load_env, engine


def main() -> int:
    # Load env using shared logic.
    _load_env()

    database_url = os.getenv("DATABASE_URL")
    openai_key = os.getenv("OPENAI_API_KEY")
    openai_model = os.getenv("OPENAI_MODEL", "gpt-4.1")

    print(f"DATABASE_URL set: {'yes' if database_url else 'no'}")
    print(f"OPENAI_API_KEY set: {'yes' if openai_key else 'no'}")
    print(f"OPENAI_MODEL: {'present' if os.getenv('OPENAI_MODEL') else 'default (gpt-4.1)'}")

    # DB ping
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1")).scalar()
        print(f"DB ping: ok ({result})")
    except Exception as exc:
        print(f"DB ping: failed ({exc})")
        return 1

    # OpenAI minimal call
    if not openai_key:
        print("OpenAI call skipped: OPENAI_API_KEY not set")
        return 0

    try:
        from openai import OpenAI

        client = OpenAI(api_key=openai_key)
        response = client.chat.completions.create(
            model=openai_model,
            messages=[
                {"role": "system", "content": "Reply with a short status message."},
                {"role": "user", "content": "smoke test"},
            ],
            max_tokens=20,
            temperature=0,
        )
        content = response.choices[0].message.content
        print(f"OpenAI call: ok ({content})")
    except Exception as exc:
        print(f"OpenAI call: failed ({exc})")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
