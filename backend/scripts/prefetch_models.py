"""Download all local models at image build time."""
from app.settings import get_settings
from fastembed import SparseTextEmbedding, TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder

s = get_settings()
for name in {s.embedding_model, "sentence-transformers/all-MiniLM-L6-v2"}:
    list(TextEmbedding(model_name=name).embed(["warmup"]))
list(SparseTextEmbedding(model_name=s.sparse_model).embed(["warmup"]))
list(TextCrossEncoder(model_name=s.reranker_model).rerank("q", ["d"]))
print("models ready")
