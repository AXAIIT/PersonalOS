"""Small, source-linked examples for the isolated test profile."""
from io import BytesIO
import uuid

from django.conf import settings
from django.db import transaction
from PIL import Image, ImageDraw

from .content import register_asset, store_blob, write
from .models import Asset
from .paper_data import matching_papers


def attention_figure():
    key = uuid.uuid5(uuid.NAMESPACE_URL, "personalos:paper-demo:attention-diagram")
    if not Asset.objects.filter(pk=key).exists():
        image = Image.new("RGB", (740, 192), "#f9f5ed")
        draw = ImageDraw.Draw(image)
        stages = ((35, "Q K V"), (211, "Scaled scores"), (387, "Softmax"), (563, "Weighted V"))
        for index, (x, title) in enumerate(stages):
            draw.rounded_rectangle((x, 53, x + 142, 138), radius=13, fill="#e7dfd0", outline="#786d5f", width=2)
            draw.text((x + 71, 96), title, anchor="mm", fill="#332d27", font_size=15)
            if index != len(stages) - 1:
                draw.line((x + 147, 96, x + 170, 96), fill="#786d5f", width=2)
                draw.polygon([(x + 170, 96), (x + 163, 91), (x + 163, 101)], fill="#786d5f")
        raw = BytesIO()
        image.save(raw, format="PNG")
        digest, size = store_blob([raw.getvalue()])
        register_asset("缩放点积注意力示意图.png", "论文测试样例", digest, size, key=key, queue=False)
    return {"asset": str(key), "caption": "缩放点积注意力的计算顺序，按原文 §3.2.1 绘制。",
            "alt": "Q、K、V 输入后计算缩放分数，经过 Softmax，再求 V 的加权和。"}


@transaction.atomic
def seed_papers():
    flag = settings.DATA_ROOT / "paper-demo-initialized"
    if settings.PROFILE != "test" or flag.exists():
        return
    examples = [
        {
            "arxiv_id": "1706.03762", "arxiv_version": "v7", "title": "Attention Is All You Need",
            "authors": ["Ashish Vaswani", "Noam Shazeer", "Niki Parmar", "Jakob Uszkoreit", "Llion Jones",
                        "Aidan N. Gomez", "Lukasz Kaiser", "Illia Polosukhin"],
            "venue": "NeurIPS", "year": 2017, "preprint_year": 2017,
            "topics": ["注意力机制", "自然语言处理"], "publication": "published",
            "source_url": "https://arxiv.org/abs/1706.03762v7", "pdf_url": "https://arxiv.org/pdf/1706.03762v7",
            "summary": "Transformer 用注意力组织序列信息，并在文中的机器翻译任务上进行了验证。",
            "problem": "如何降低循环结构对训练并行化的限制，同时建模序列内的依赖关系？",
            "method": r"注意力先计算查询与键的相似度，再用归一化权重聚合值。缩放项为 \(\sqrt{d_k}\)。"
                      "\n\n" r"\[\operatorname{Attention}(Q,K,V)=\operatorname{softmax}\left(\frac{QK^\top}{\sqrt{d_k}}\right)V\]",
            "evidence": [{"metric": "英德翻译 BLEU", "result": "28.4", "unit": "BLEU",
                          "baseline": "ConvS2S Ensemble · 26.36", "conditions": "WMT 2014 英语到德语，Transformer big",
                          "location": "原文 Table 2"}],
            "analysis": "该组对比支持论文在对应机器翻译评测中的结论。端侧时延仍需按目标硬件和序列长度测量。",
            "limitations": "结果来自特定任务与模型设置，不能直接外推到其他语言、数据集和部署环境。",
            "related": "FlashAttention 系列讨论了相同注意力计算在 GPU 上如何降低内存访问开销。",
        },
        {
            "arxiv_id": "2205.14135", "title": "FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness",
            "venue": "NeurIPS", "year": 2022, "topics": ["注意力机制", "推理优化"],
            "publication": "published", "source_url": "https://arxiv.org/abs/2205.14135",
        },
        {
            "arxiv_id": "2307.08691", "title": "FlashAttention-2: Faster Attention with Better Parallelism and Work Partitioning",
            "authors": ["Tri Dao"], "venue": "ICLR", "year": 2024, "preprint_year": 2023,
            "topics": ["注意力机制", "推理优化"], "publication": "published",
            "source_url": "https://arxiv.org/abs/2307.08691",
        },
        {
            "arxiv_id": "2106.09685", "title": "LoRA: Low-Rank Adaptation of Large Language Models",
            "venue": "ICLR", "year": 2022, "preprint_year": 2021, "topics": ["模型微调", "自然语言处理"],
            "publication": "published", "source_url": "https://openreview.net/forum?id=nZeVKeeFYf9",
            "code_url": "https://github.com/microsoft/LoRA",
        },
    ]
    for draft in examples:
        if matching_papers(draft).exists():
            continue
        if draft["arxiv_id"] == "1706.03762":
            draft["figures"] = [attention_figure()]
        key = uuid.uuid5(uuid.NAMESPACE_URL, "personalos:paper-demo:" + draft["arxiv_id"])
        snapshot = {"body": "", "files": [], **draft}
        write(key, "papers", snapshot, snapshot, False, 0, "publish", queue=False)
    transaction.on_commit(lambda: flag.touch())
