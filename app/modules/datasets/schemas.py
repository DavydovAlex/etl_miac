from pydantic import BaseModel, ConfigDict, TypeAdapter, field_validator

from app.core.utils import sanitize_ident
from app.modules.datasets.enums import ColumnDataType

class CleanSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

class DatasetColumnSchema(CleanSchema):
    field_name: str
    source_column_name: str | None = None
    column_index: int | None = None
    data_type: ColumnDataType = ColumnDataType.STRING
    is_required: bool = True
    description: str | None = None

    @field_validator("field_name")
    @classmethod
    def clean_field_name(cls, v: str) -> str:
        return sanitize_ident(v)

    @field_validator("column_index", mode="before")
    @classmethod
    def parse_col_idx(cls, v: object) -> int | None:
        if v in ("", None, 0, "0"):
            return None
        val = int(str(v))
        return val if val > 0 else None

class DatasetParamSchema(CleanSchema):
    param_name: str
    param_type: str = "text"
    default_label: str = ""
    is_required: bool = True

    @field_validator("param_name")
    @classmethod
    def clean_param_name(cls, v: str) -> str:
        return sanitize_ident(v)

class DictionaryGridSchema(CleanSchema):
    headers: list[str]
    rows: list[list[str]]

ColumnsListAdapter = TypeAdapter(list[DatasetColumnSchema])
ParamsListAdapter = TypeAdapter(list[DatasetParamSchema])