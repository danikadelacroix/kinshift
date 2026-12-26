from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from KINSHIFT_* environment variables, or a local .env file."""

    model_config = SettingsConfigDict(env_prefix="KINSHIFT_", env_file=".env", extra="ignore")

    # The app role is subject to row-level security. The owner role runs migrations only.
    database_url: str = "postgresql+asyncpg://kinshift_app@localhost:54329/kinshift"
    migrations_url: str = "postgresql+asyncpg://kinshift_owner@localhost:54329/kinshift"

    # Run the background worker inside the API process. Fine for development;
    # in production the worker is its own always-on process.
    inline_worker: bool = True

    # A sandbox clock runs this many times faster than real time.
    sandbox_clock_scale: float = 60.0
    sandbox_ttl_seconds: int = 2 * 60 * 60
    sandbox_max_inbound_messages: int = 300
    # In a sandbox the visitor is the owner (spec 004, rule 13).
    sandbox_max_owner_actions: int = 200
    sandbox_max_owner_messages: int = 100

    # Real seconds to wait for follow-up messages before reading a chat.
    debounce_seconds: float = 3.0

    # A job whose worker died is handed to another worker after this long.
    job_visibility_seconds: float = 60.0

    # The model that reads messages and words the front desk's replies. Works
    # with OpenAI, or any provider that copies its API (set llm_base_url to
    # that provider's address). With no key, keywords read and the fixed
    # sentences are sent.
    llm_api_key: str = ""
    llm_model: str = ""
    llm_base_url: str = ""
    # A different model for wording replies; empty means the reader's model.
    llm_writer_model: str = ""
    # The model that holds an applicant's two answers against the checklist
    # (spec 009). Empty means keyword matching marks, whatever else is set: a
    # model marks only once its published numbers say it may (section 3.8).
    llm_marker_model: str = ""
    # The model that reads a caregiver's report answers and what a client's
    # family writes (spec 011). Empty means the word lists read them, whatever
    # else is set: a model reads only once its published numbers say it may
    # (`care_scoring.may_read`).
    llm_care_model: str = ""
    # A reply waits this many real seconds for its draft, then the fixed
    # sentence goes (spec 006, rule 30).
    llm_writer_timeout_seconds: float = 8.0
    # The most model calls the whole site may make in one real day. It is
    # counted in memory, so it starts again when the app restarts: the limit
    # set at the provider is the real ceiling on money.
    llm_daily_call_cap: int = 1000

    # The built web app (web/out). Empty means the API serves no pages.
    web_dir: str = ""

    # Limits on strangers (spec 003, rule 13). They are kept in memory, which is
    # right only while there is one process.
    sandbox_per_address: int = 5
    sandbox_window_seconds: float = 10 * 60
    sandbox_max_live: int = 200
    # Behind a host's proxy every request seems to come from the proxy. Only
    # then is the visitor's address read from the header the proxy adds.
    trust_proxy: bool = False
    # Some hosts name the visitor in a header of their own (Fly.io: Fly-Client-IP)
    # and put their own address last in X-Forwarded-For. If set, this header is
    # read instead. Only safe when the proxy always sets it itself.
    visitor_address_header: str = ""

    # A timeline stream ends after this long; the browser reconnects by itself.
    stream_lifetime_seconds: float = 10 * 60
    # A quiet stream sends a comment this often, so a proxy does not decide the
    # connection is idle and cut it.
    stream_keepalive_seconds: float = 15.0
    # Health fails if the in-process worker has not looked for work for this long.
    worker_stale_seconds: float = 60.0

    # The most model calls one sandbox may make.
    sandbox_model_call_cap: int = 60
