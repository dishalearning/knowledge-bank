from langchain.agents import create_agent
from langchain.chat_models import init_chat_model

from app.config import settings
from app.prompts.loader import load_prompt
from app.schemas import QuestionSet

model = init_chat_model(
    f"google_genai:{settings.GEMINI_MODEL}", api_key=settings.GEMINI_API_KEY
)


agent = create_agent(
    model=model, system_prompt=load_prompt("tutor"), response_format=QuestionSet
)
