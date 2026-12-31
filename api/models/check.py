"""Sends one tiny request to each model that is set, and says in plain words what is wrong.

make model-check
"""

import sys

from pydantic import BaseModel

from api.models.ask import ask
from api.models.contract import ModelError, NoModelError
from api.models.settings import embedding_model, model


class Word(BaseModel):
    word: str


def check_model() -> str:
    about = model().about()
    rules = "This is a test of the connection. Reply with the word that the data holds."
    if ask("connection", rules, {"word": "ready"}, Word).word.strip().lower() != "ready":
        return f"{about.model} answered in the right form, but not with the word we asked for."
    if not about.host:
        return "The fake model works. Its replies are canned, and nothing is sent anywhere."
    return f"{about.model} at {about.host} works. Text from documents will be sent there."


def check_embeddings() -> str:
    about = embedding_model().about()
    size = len(embedding_model().embed(["ready"], 600)[0])
    place = f" Text from documents will be sent to {about.host}." if about.host else ""
    return f"The search model {about.model} works ({size} numbers for each text).{place}"


def main() -> int:
    try:
        print(check_model())
    except NoModelError:
        print("No language model is set. Set MODEL_PROVIDER and the lines after it in .env.")
        return 1
    except ModelError as error:
        print(f"The language model does not work. {error}")
        return 1
    try:
        print(check_embeddings())
    except NoModelError:
        print("No search model is set, so search uses words only. That is fine.")
    except ModelError as error:
        print(f"The search model does not work. {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
