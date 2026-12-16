"""Download de twee lokale modellen één keer, zodat de server daarna direct start (en offline werkt)."""
from app.judge import NLIJudge
from app.retrieval import EmbeddingRetriever

if __name__ == "__main__":
    print(f"Downloaden: {EmbeddingRetriever.MODEL}")
    EmbeddingRetriever()
    print(f"Downloaden: {NLIJudge.MODEL} (~1 GB)")
    NLIJudge()
    print("Klaar. Beide modellen staan in de lokale cache.")
