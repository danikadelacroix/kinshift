"""The app with a stand-in for the model, to look at every state of a worded
reply with no key.

    KINSHIFT_WEB_DIR=web/out uv run uvicorn --app-dir scripts review_app:app --port 8767

Keywords still read, but the reader says it is a model, so the pages show what
they show when one is. A careless writer words the replies and gets about six
drafts in ten wrong on purpose, so a few typed messages show a worded reply, a
refused draft and a model that could not be reached. Nothing leaves this
machine and nothing is spent, whatever `.env` holds.

Never deployed: the image runs `kinshift.api.main:app`.
"""

from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.llm import KeywordDeskReader, RuleBasedReader
from kinshift.simulator import CarelessWriter


class ReadsLikeAModel(KeywordDeskReader):
    """Keywords, counted against the caps the way a model's calls are."""

    model = "stand-in"
    uses_model = True


app = create_app(
    settings=Settings(llm_api_key="", llm_model=""),
    reader=RuleBasedReader(), desk=ReadsLikeAModel(), writer=CarelessWriter(seed=7),
)
