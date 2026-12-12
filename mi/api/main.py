from fastapi import FastAPI

app = FastAPI(title="Meme Intelligence")


@app.get("/health")
def health() -> dict[str, str]:
    """Report that the API process can serve requests."""
    return {"status": "ok"}
