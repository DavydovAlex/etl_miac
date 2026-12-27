function pipelineBuilder(initData) {
  return {
    datasetsParams: initData.datasetsParams || {},
    allDatasets: initData.allDatasets || [],
    steps: (initData.steps && initData.steps.length)
      ? initData.steps
      : [
          {
            step_type: "dataset",
            alias: "t_main",
            dataset_id: "",
            sql_text: "",
            handler_name: "",
            row_source_alias: "",
            row_batch_size: 1,
            row_deduplicate: false,
            dm_source_alias: "t_main",
            dm_target_table: "",
            dm_write_mode: "replace_slice",
            dm_slice_column: "report_month",
            dm_slice_param: "report_month",
            dm_index_columns: "",
            inputs: []
          }
        ],
    exports: initData.exports || [],

    getDatasetLabel(id) {
      const found = this.allDatasets.find(d => String(d.id) === String(id));
      return found ? `[${found.kindLabel}] ${found.title} (${found.code})` : "";
    },

    onDatasetChange(step) {
      const declared = this.datasetsParams[String(step.dataset_id)] || [];
      if (!declared.length) return;
      const existing = new Set((step.inputs || []).map(b => b.param_name));
      declared.forEach(p => {
        if (!existing.has(p.param_name)) {
          step.inputs.push({
            param_name: p.param_name,
            source_mode: "manual",
            label: p.default_label || p.param_name,
            param_type: p.param_type || "text",
            is_required: p.is_required,
            ref_step_order: "",
            ref_param_name: "",
            ref_table_alias: "",
            ref_column_name: ""
          });
        }
      });
    },

    addStep(type) {
      const num = this.steps.length + 1;
      const prevAlias = this.steps.length ? this.steps[this.steps.length - 1].alias : "t_main";
      let defaultAlias = "t_step_" + num;
      if (type === "sql") defaultAlias = "t_joined_" + num;
      if (type === "datamart_write") defaultAlias = "dm_export_" + num;

      this.steps.push({
        step_type: type,
        alias: defaultAlias,
        dataset_id: "",
        sql_text: "",
        handler_name: "",
        row_source_alias: prevAlias,
        row_batch_size: 1,
        row_deduplicate: false,
        dm_source_alias: prevAlias,
        dm_target_table: "",
        dm_write_mode: "replace_slice",
        dm_slice_column: "report_month",
        dm_slice_param: "report_month",
        dm_index_columns: "",
        inputs: []
      });
    },

    removeStep(idx) {
      if (this.steps.length <= 1) return;
      this.steps.splice(idx, 1);
    },

    moveUp(idx) {
      if (idx <= 0) return;
      [this.steps[idx - 1], this.steps[idx]] = [this.steps[idx], this.steps[idx - 1]];
    },

    moveDown(idx) {
      if (idx >= this.steps.length - 1) return;
      [this.steps[idx], this.steps[idx + 1]] = [this.steps[idx + 1], this.steps[idx]];
    },

    addInput(stepIdx) {
      this.steps[stepIdx].inputs.push({
        param_name: "",
        source_mode: "manual",
        label: "",
        param_type: "text",
        is_required: true,
        ref_step_order: "",
        ref_param_name: "",
        ref_table_alias: "",
        ref_column_name: ""
      });
    },

    removeInput(stepIdx, bIdx) {
      this.steps[stepIdx].inputs.splice(bIdx, 1);
    },

    hasRowInputs(step) {
      return (step.inputs || []).some(b => b.source_mode === "from_step_rows");
    },

    addExport() {
      const lastAlias = this.steps.length ? this.steps[this.steps.length - 1].alias : "";
      this.exports.push({
        source_alias: lastAlias,
        file_format: "xlsx",
        filename_template: "",
        sheet_name: "",
        max_rows_per_file: "",
        csv_delimiter: ";"
      });
    },

    removeExport(idx) {
      this.exports.splice(idx, 1);
    },

    prepareSubmit() {
      const payload = this.steps.map(s => {
        let cfg = {};
        if (this.hasRowInputs(s)) {
          cfg.row_driver = {
            source_alias: s.row_source_alias || "",
            batch_size: parseInt(s.row_batch_size) || 1,
            deduplicate: !!s.row_deduplicate
          };
        }
        if (s.step_type === "datamart_write") {
          cfg = {
            ...cfg,
            source_alias: s.dm_source_alias || "",
            target_table: s.dm_target_table || s.alias,
            write_mode: s.dm_write_mode || "replace_slice",
            slice_column: s.dm_slice_column || "",
            slice_param: s.dm_slice_param || "",
            index_columns: s.dm_index_columns || ""
          };
        }
        return { ...s, config: cfg };
      });
      this.$refs.stepsJson.value = JSON.stringify(payload);
      this.$refs.exportsJson.value = JSON.stringify(this.exports);
    }
  };
}