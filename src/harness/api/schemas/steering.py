from pydantic import BaseModel, Field


class SteerRunRequest(BaseModel):
    session_id: str = Field(min_length=1, description="Session ID from the run_started event.")
    run_id: str = Field(min_length=1, description="Active run ID from the run_started event.")
    content: str = Field(min_length=1, description="Instruction to queue for the active run.")


class UpdateSteerRequest(BaseModel):
    content: str = Field(min_length=1, description="Replacement instruction for a pending steer.")
