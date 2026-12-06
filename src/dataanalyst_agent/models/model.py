import os
from dotenv import load_dotenv
from openai import OpenAI
from langchain_openai import ChatOpenAI

load_dotenv()



def get_model(reasoning_effort: str | None = None, model_name: str | None = None):
    kwargs = {"reasoning_effort": reasoning_effort} if reasoning_effort is not None else {}
    return ChatOpenAI(
        model=model_name or os.getenv("MESHAPI_MODEL_NAME"),
        api_key=os.getenv("MESHAPI_API_KEY"),
        base_url=os.getenv("MESHAPI_BASE_URL"),
        max_retries=4,
        temperature=0.3,
        **kwargs,
    )
