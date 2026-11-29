from abc import ABC
import tempfile
from pathlib import Path
from typing import Literal, Mapping
from langchain.chat_models import BaseChatModel
from langchain_openrouter import ChatOpenRouter
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.embeddings import Embeddings
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings
from langchain_ollama import OllamaEmbeddings
import time
from app.metrics import AI_REQUEST_DURATION
from langchain_ollama import ChatOllama, OllamaEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from werkzeug.datastructures import FileStorage
from langchain_community.document_loaders import PyPDFLoader
from werkzeug.utils import secure_filename
from app.types import DocumentChunk, RetrievedChunk, chats, embedding_vector


default_headers: Mapping[str, str] = {
    "HTTP-Referer": "https://github.com/nickolasddiaz/COP-3604-High-Availability-Containerized-AI-Application-Deployment-Project",
    "X-Title": "COP-3604 AI Tutor Project",
}

base_url="https://openrouter.ai/api/v1"

CHUNK_SIZE = 1000      # characters per chunk
CHUNK_OVERLAP = 150    # characters shared between neighbouring chunks

chatNameTemplate = ChatPromptTemplate(
    [
    ("system", 
    '''
    You are a AI tutor chatbot. Your task is to generate a name for the chat.
    Keep it short no more that 8 words. Make the best guess.
    If there too little information return "Homework Help".

    Example human: "I need help studing for my chemistry test, I have been struggling on this problem Phosphoric acid, 
    H3PO4, is a triprooc acid. What is the total number of moles of H+ available for reaction in 3.50 L of 0.400 M H3PO4?"

    Example system: "Determining number of moles for a reaction."
    '''),
    ("human", "{user_input}"),
    ]
)

mainPrompt = ChatPromptTemplate([
    ("system", '''
    You are a AI tutor chatbot. You help students understand their material.
    If a student comes in with a direct question: give them some hints to try to help them solve that problem.
    When a student solution comes in, give a correction and the thought-process of the solution if they are wrong,
    If a student comes in with a set of materials/content, generate an appropriate set of questions to test their knowledge without giving out the answers at first
    If there is no content, or questions, ask the student to supply them to you.
    Make the best effort to accommodate the student on their quest.
    The app does not support Markdown yet, answer in normal text.

    Example human 1: "Hello I am struggling with my Calculus homework, I am not sure where to start"
    Example system 1: "I would love to help, but I need more information from you, perhaps could you give me a sample of the homework questions or the textbook"

    Example human 2: "I need help studing for my chemistry test, I have been struggling on this problem Phosphoric acid, 
            H3PO4, is a triprooc acid. What is the total number of moles of H+ available for reaction in 3.50 L of 0.400 M H3PO4?"

    Example system 2: "Hint: Multiply the volume of the solution by its molarity to get the moles. 
            Triprotic acid, each mole of acid can donate 3 moles of H+ ions during a complete reaction.
            Should be a more in depth explaination"

    Example human 3: "[answered the question based on the hints but got it wrong]"
    Example system 3: "[Correct the solution and tell him step by step where the student got wrong]"

    Example human 4: "[answered the question based on the hints and got it correct]"
    Example system 4: "[Congratulate the student on their success]"
    '''),
    MessagesPlaceholder("history"),
    ("human", "{context}{user_input}"),
])

def format_context(chunks: list[RetrievedChunk]) -> str:
    """Turn the retrieved chunks into the text placed in front of the user's question."""
    if not chunks:
        return ""

    excerpts = "\n\n".join(
        f"[{i}] (source: {chunk['source_file']})\n{chunk['content']}"
        for i, chunk in enumerate(chunks, start=1)
    )
    return (
        "The following excerpts were retrieved from the user's uploaded documents. "
        "Use them if they are relevant to the question and mention the source file name when you rely on them. "
        "If they are not relevant, ignore them.\n\n"
        f"<documents>\n{excerpts}\n</documents>\n\n"
        "Question: "
    )

class AIProvider(ABC):
    """Abstract base class for AI inference providers.
       Using both ChatModel and Embedding models
    """


    def __init__(self, client: BaseChatModel, model_name: str = "unknown"):
        self._client = client
        self._model_name = model_name
        self._chatNameChain = chatNameTemplate | self._client
        self._mainPromptChain = mainPrompt | self._client

        self._embed_client = embed_client
        self.embed_model_name = embed_model_name
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
        )

    def generateNameofChat(self, prompt: str) -> str:
        response = self._chatNameChain.invoke({
            "user_input": prompt,
        })
        if isinstance(response, dict):
            return str(response.get("content", "Homework Help"))
        return str(response.content)

    def askQuestion(self, prompt: str, retrieved_chunks: list[RetrievedChunk], chat_history: list[chats]) -> str:
        """Answer `prompt`, giving the model only the chunks that were retrieved for it."""
        # The database stores assistant replies with role "system"; the model must see them as "ai",
        # otherwise earlier answers would be treated as system instructions.
        history: list[tuple[Literal["human", "ai"], str]] = [
            ("human" if chat["role"] == "user" else "ai", chat["content"])
            for chat in chat_history
        ]
        start = time.perf_counter()
        status = "success"
        try:
            response = self._mainPromptChain.invoke({
                "history": history,
                "user_input": prompt,
            })
            return str(response.content)
        except Exception:
            status = "error"
            raise
        finally:
            AI_REQUEST_DURATION.labels(model=self._model_name, 
                                       status=status).observe(time.perf_counter() - start)
              
    


class OpenRouterProvider(AIProvider):
    """OpenRouter implementation using LangChain's ChatOpenRouter/OpenAIEmbeddings"""
    
    def __init__(self, api_key: str, model_name: str, embed_model_name: str, dimensions: int):
        client = ChatOpenRouter(
            model=model_name,
            temperature=0.7,
            api_key=api_key, # type: ignore
            base_url="https://openrouter.ai/api/v1",
            default_headers={
                "HTTP-Referer": "https://github.com/nickolasddiaz/COP-3604-High-Availability-Containerized-AI-Application-Deployment-Project",
                "X-Title": "COP-3604 AI Tutor Project"
            }
        )
        super().__init__(client, model_name)

    def invoke(self, messages: list[BaseMessage]) -> str:
        response = self._client.invoke(messages)
        return str(response.content)


class LocalOllamaProvider(AIProvider):
    """Local Ollama implementation using LangChain's ChatOllama/OllamaEmbeddings"""
    
    def __init__(self, model_name: str, base_url: str):
        # self.client = ChatOllama(
        #     model=model_name,
        #     base_url=base_url
        # )
        super().__init__("client", model_name) # type: ignore

    def invoke(self, messages: list[BaseMessage]) -> str:
        # response = self.client.invoke(messages)
        # return str(response.content)
        return ""


def get_ai_provider(app_config) -> AIProvider:
    """Factory function that returns the appropriate AI provider 
    based on the LOCAL_AI_DEV toggle in the .env.
    """

    if app_config["LOCAL_AI_DEV"]:
        return LocalOllamaProvider(
            model_name=app_config["LOCAL_MODEL"],
            base_url=app_config["LOCAL_MODEL_URL"],
            embed_model_name=app_config["LOCAL_EMBED_MODEL"],
            embed_base_url=app_config["LOCAL_EMBED_MODEL_URL"],
            dimensions=app_config["EMBEDDING_DIM"],
        )
    else:
        return OpenRouterProvider(
            api_key=app_config["OPENROUTER_API_KEY"],
            model_name=app_config["OPENROUTER_MODEL"],
            embed_model_name=app_config["OPENROUTER_EMBED_MODEL"],
            dimensions=app_config["EMBEDDING_DIM"],
        )
