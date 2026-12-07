# Application entry point and helpers for extraction.
from backend.observability import stage
from backend.search.matching.embedding_text import profile_embedding_text
import os
from pathlib import Path
from typing import BinaryIO
from dotenv import load_dotenv

load_dotenv()

import pdfplumber


from backend.models import embeddings, profile_llm


def structured_output(model, schema, system, text):
    """Read `text` into `schema` with `model`; returns a validated schema instance.

    Claude is offered the schema as a tool it calls itself: some Claude models
    (Sonnet 5.5) refuse a forced tool call, and the profile schema is too complex
    for Claude's JSON-schema output mode.
    """
    llm = profile_llm(model)
    # Claude: offer the schema as a tool and take the arguments of its tool call.
    if model.startswith("claude-"):
        message = llm.bind_tools([schema], tool_choice="auto").invoke(
            [
                ("system", f"{system} Respond only by calling the {schema.__name__} tool."),
                ("human", text),
            ]
        )
        if not message.tool_calls:
            raise RuntimeError("The model answered without the structured output.")
        return schema.model_validate(message.tool_calls[0]["args"])
    # Other providers support structured output directly.
    return schema.model_validate(
        llm.with_structured_output(schema).invoke([("system", system), ("human", text)])
    )


# Define the structured candidate evidence extracted from a resume.
from backend.schemas.resume import ExtractedProfile, ResumeProfile  # Compatibility export.


@stage("resume.extract_text")
def extract_text_from_resume(path: str | BinaryIO):
    """Extract text from a PDF path or stream, using local OCR for image-only pages."""
    import shutil
    import subprocess
    from tempfile import TemporaryDirectory

    text = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text() or ""
            # Almost no text but an image on the page: probably a scan, so read it with OCR.
            if len(page_text.strip()) < 30 and page.images:
                # OCR needs the Tesseract program installed on this machine.
                executable = shutil.which("tesseract")
                if not executable:
                    raise ValueError(
                        "This PDF needs OCR. Install Tesseract on the server, then retry, or upload a text-based PDF."
                    )
                # Save the page as an image in a throwaway folder and let Tesseract read it.
                with TemporaryDirectory(prefix="career-ocr-") as directory:
                    image = Path(directory) / "page.png"
                    page.to_image(resolution=180).save(str(image))
                    result = subprocess.run(
                        [
                            executable,
                            str(image),
                            "stdout",
                            "-l",
                            os.getenv("OCR_LANGUAGES", "eng"),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=90,
                    )
                    if result.returncode:
                        raise ValueError(
                            "OCR could not read this PDF. Try a clearer scan or a text-based PDF."
                        )
                    page_text = result.stdout
            text.append(page_text)
    return "\n".join(text).strip()


def embed_and_store_profile(profile: ResumeProfile, persist_dir="vector_db"):
    """Convert the profile into an embedding and store it in ChromaDB."""

    from langchain_chroma import Chroma
    from langchain_core.documents import Document
    # The profile as text, wrapped as one document tagged as the candidate's resume.
    profile_content = profile_embedding_text(profile)

    doc = Document(
        page_content=profile_content,
        metadata={"source": "resume", "type": "candidate_profile"},
    )

    embedder = embeddings()

    # Create the local vector database directory on the first run.
    if not os.path.exists(persist_dir):
        os.makedirs(persist_dir)

    # Embed the document and save it in the local vector database.
    vector_storage = Chroma.from_documents(
        documents=[doc], embedding=embedder, persist_directory=persist_dir
    )

    print(f"Profile Embedded and Stored Successfully in {persist_dir}")
    return vector_storage
