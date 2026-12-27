from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from app.core.utils import sanitize_ident
from app.modules.pipelines.enums import BindingSourceMode, ExportFormat, StepType

class CleanSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

class StepInputSchema(CleanSchema):
    param_name: str
    source_mode: BindingSourceMode = BindingSourceMode.MANUAL
    label: str = ""
    param_type: str = "text"
    is_required: bool = True
    ref_step_order: int | None = None
    ref_param_name: str | None = None
    ref_table_alias: str | None = None
    ref_column_name: str | None = None

    @field_validator("param_name")
    @classmethod
    def clean_param_name(cls, v: str) -> str:
        return sanitize_ident(v)

    @field_validator("ref_step_order", mode="before")
    @classmethod
    def empty_str_to_none(cls, v: object) -> object:
        return None if v in ("", None) else v

class PipelineStepSchema(CleanSchema):
    step_type: StepType = StepType.DATASET
    alias: str = ""
    dataset_id: int | None = None
    dataset_version_id: int | None = None
    sql_text: str | None = None
    handler_name: str | None = None
    config: dict = Field(default_factory=dict)
    inputs: list[StepInputSchema] = Field(default_factory=list)

    @field_validator("dataset_id", "dataset_version_id", mode="before")
    @classmethod
    def empty_id_to_none(cls, v: object) -> object:
        return None if v in ("", None) else v

class PipelineExportSchema(CleanSchema):
    source_alias: str = ""
    file_format: ExportFormat = ExportFormat.XLSX
    filename_template: str = ""
    sheet_name: str | None = None
    max_rows_per_file: int | None = None
    csv_delimiter: str = ";"

    @field_validator("max_rows_per_file", mode="before")
    @classmethod
    def empty_limit_to_none(cls, v: object) -> object:
        if v in ("", None, 0, "0"):
            return None
        val = int(str(v))
        return val if val > 0 else None

StepsListAdapter = TypeAdapter(list[PipelineStepSchema])
ExportsListAdapter = TypeAdapter(list[PipelineExportSchema])