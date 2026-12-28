"""Local BGE token accounting for ingestion and prompt evidence."""
from functools import lru_cache

from tokenizers import Tokenizer


@lru_cache(maxsize=1)
def tokenizer():
    tok = Tokenizer.from_file("storage/models/bge/tokenizer.json")
    tok.no_truncation()
    tok.no_padding()
    return tok


def split_document(text):
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    @lru_cache(maxsize=32000)
    def length(piece):
        return len(tokenizer().encode(piece, add_special_tokens=False).ids)

    return RecursiveCharacterTextSplitter(
        chunk_size=256, chunk_overlap=32, length_function=length
    ).split_text(text)


def pack(documents, budget=2400):
    """Keep a ranked prefix, counting source headers and clipping the last passage."""
    result = []
    for doc in documents:
        entry = f"CONTENT: {doc}"
        encoding = tokenizer().encode(entry + "\n\n", add_special_tokens=False)
        if len(encoding.ids) > budget:
            if budget:
                clipped = entry[:encoding.offsets[budget - 1][1]]
                if clipped.partition("\n")[2].strip():
                    result.append(clipped)
            break
        result.append(entry)
        budget -= len(encoding.ids)
    return result
