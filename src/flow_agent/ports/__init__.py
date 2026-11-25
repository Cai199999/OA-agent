"""外部依赖端口（Ports）。

业务代码只依赖这里的 Protocol；具体实现（Outbox/Redis Stream/Kafka、
本地向量库/Milvus、DeepSeek/vLLM）通过适配器替换。
"""
