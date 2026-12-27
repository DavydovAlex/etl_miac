import polars as pl

from app.modules.pipelines.handlers.registry import HandlerContext, register_handler

@register_handler("normalize_fio_example")
def normalize_fio_example(ctx: HandlerContext) -> pl.DataFrame:
    """
    Пример обработчика: читает таблицу, указанную в параметре :source_table (или 't_main'),
    приводит ФИО к верхнему регистру и убирает лишние пробелы.
    """
    src_table = str(ctx.params.get("source_table") or "t_main")
    df = ctx.read_table(src_table)
    if df.is_empty():
        return df

    text_cols = [c for c in ("surname", "firstname", "lastname") if c in df.columns]
    if text_cols:
        df = df.with_columns(
            [pl.col(c).str.strip_chars().str.to_uppercase().alias(c) for c in text_cols]
        )
    return df