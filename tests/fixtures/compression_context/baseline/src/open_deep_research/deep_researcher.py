# 历史节点源代码夹具；测试用当前命名空间编译，不作为生产模块导入。
async def compress_research(state: ResearcherState, config: RunnableConfig):
    """生成完整的紧凑笔记，并将真实工具来源作为独立状态交给上游。"""
    configurable = Configuration.from_runnable_config(config)
    researcher_messages = state.get("researcher_messages", [])
    sources = [url for url in source_urls_from_messages(researcher_messages)
               if is_allowed_source_url(url, configurable.source_allowed_domains)]

    def factory(budget):
        """只调整受限输出预算，不删除研究历史来掩盖模型失败。"""
        return configurable_model.with_config({
            **model_options(configurable.compression_model, configurable.deepseek_thinking_enabled),
            "model": configurable.compression_model, "max_tokens": budget,
            "api_key": get_api_key_for_model(configurable.compression_model, config),
            "tags": ["langsmith:nostream"],
        })

    compressed = await compress_with_budget(
        factory, researcher_messages,
        initial_tokens=min(configurable.compression_model_max_tokens, configurable.compression_max_output_tokens),
        max_tokens=configurable.compression_max_output_tokens,
        source_urls=sources, max_attempts=configurable.compression_max_attempts,
    )
    raw_notes_content = "\n".join([
        str(message.content) 
        for message in filter_messages(researcher_messages, include_types=["tool", "ai"])
    ])
    return {
        "compressed_research": compressed.text, "raw_notes": [raw_notes_content],
        "source_urls": list(compressed.source_urls),
        "compression_attempts": compressed.attempts,
        "compression_output_budget": compressed.output_tokens_budget,
    }
