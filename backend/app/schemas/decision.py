from pydantic import BaseModel


class DecisionConfirmation(BaseModel):
    content: str
