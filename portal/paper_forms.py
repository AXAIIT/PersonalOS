from django import forms

from .models import Asset
from .paper_data import EVIDENCE, identifier, split_terms


class PaperForm(forms.Form):
    base_version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    title = forms.CharField(label="论文标题", max_length=240)
    authors = forms.CharField(label="作者", required=False, max_length=4000,
                             widget=forms.Textarea(attrs={"rows": 2}), help_text="每行一位，保留作者顺序。")
    venue = forms.CharField(label="会议或期刊", required=False, max_length=140)
    year = forms.IntegerField(label="正式发表年份", required=False, min_value=1000, max_value=9999)
    preprint_year = forms.IntegerField(label="预印本年份", required=False, min_value=1000, max_value=9999)
    publication = forms.ChoiceField(label="发表状态", required=False,
                                    choices=(("", "未标注"), ("preprint", "预印本"), ("published", "已发表")))
    topics = forms.CharField(label="研究方向", required=False, max_length=600,
                            help_text="多个主题用逗号或分号分隔。")
    doi = forms.CharField(label="DOI", required=False, max_length=512)
    arxiv_id = forms.CharField(label="arXiv 编号", required=False, max_length=150)
    arxiv_version = forms.CharField(label="arXiv 版本", required=False, max_length=12,
                                    help_text="例如 v2，也可以直接填写在编号后。")
    source_url = forms.URLField(label="原文入口", required=False, assume_scheme="https")
    reference_url = forms.URLField(label="参考书目或解读链接", required=False, assume_scheme="https")
    pdf_url = forms.URLField(label="PDF 链接", required=False, assume_scheme="https")
    code_url = forms.URLField(label="代码链接", required=False, assume_scheme="https")
    data_url = forms.URLField(label="数据链接", required=False, assume_scheme="https")
    metadata_source = forms.CharField(label="书目来源", required=False, max_length=180, widget=forms.HiddenInput)
    summary = forms.CharField(label="一句话总结", required=False, max_length=1000,
                             widget=forms.Textarea(attrs={"rows": 2}))
    problem = forms.CharField(label="研究问题", required=False, max_length=12000,
                             widget=forms.Textarea(attrs={"rows": 3}))
    method = forms.CharField(label="核心方法", required=False, max_length=12000,
                            widget=forms.Textarea(attrs={"rows": 5}),
                            help_text=r"行内公式使用 \(...\)，独立公式使用 \[...\]。")
    analysis = forms.CharField(label="本站对实验的解读", required=False, max_length=12000,
                              widget=forms.Textarea(attrs={"rows": 3}))
    limitations = forms.CharField(label="适用边界", required=False, max_length=12000,
                                 widget=forms.Textarea(attrs={"rows": 3}))
    related = forms.CharField(label="相关工作", required=False, max_length=12000,
                             widget=forms.Textarea(attrs={"rows": 3}))
    files = forms.MultipleChoiceField(label="可公开下载的附件", required=False, choices=(),
                                      help_text="只选择允许随论文条目公开的文件。")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["files"].choices = [(str(a.pk), a.name) for a in available_assets()]

    def clean(self):
        data = super().clean()
        if data.get("doi"):
            try:
                kind, doi, _ = identifier(data["doi"])
                if kind != "doi":
                    raise ValueError
                data["doi"] = doi
            except ValueError:
                self.add_error("doi", "请输入论文的 DOI。")
        if data.get("arxiv_id") or data.get("arxiv_version"):
            try:
                kind, key, version = identifier(data.get("arxiv_id", ""))
                if kind != "arxiv":
                    raise ValueError
                requested_version = data.get("arxiv_version", "").lower() or version
                if version and requested_version != version:
                    raise ValueError
                if identifier(key + requested_version) != ("arxiv", key, requested_version):
                    raise ValueError
                data["arxiv_id"], data["arxiv_version"] = key, requested_version
            except ValueError:
                self.add_error("arxiv_id", "请输入有效的 arXiv 编号，并核对版本。")
        if data.get("source_url"):
            try:
                kind, key, version = identifier(data["source_url"])
            except ValueError:
                pass
            else:
                if kind == "doi" and not data.get("doi"):
                    data["doi"] = key
                if kind == "arxiv" and not data.get("arxiv_id"):
                    data["arxiv_id"], data["arxiv_version"] = key, version
        return data

    def payload(self):
        data = {key: value for key, value in self.cleaned_data.items() if key != "base_version"}
        data["authors"] = [line.strip() for line in data["authors"].splitlines() if line.strip()]
        data["topics"] = split_terms(data["topics"])
        if not data["reference_url"]:
            data.pop("reference_url")
        return data


def available_assets():
    return Asset.objects.filter(archived=False).order_by("name", "id")


class EvidenceForm(forms.Form):
    metric = forms.CharField(label=EVIDENCE["metric"], max_length=180)
    result = forms.CharField(label=EVIDENCE["result"], max_length=180)
    unit = forms.CharField(label=EVIDENCE["unit"], max_length=90, help_text="没有单位时填写「无量纲」。")
    baseline = forms.CharField(label=EVIDENCE["baseline"], max_length=240, help_text="没有对比基线时填写「不适用」。")
    conditions = forms.CharField(label=EVIDENCE["conditions"], max_length=500)
    location = forms.CharField(label=EVIDENCE["location"], max_length=160)


class FigureForm(forms.Form):
    asset = forms.ChoiceField(label="方法图", choices=())
    caption = forms.CharField(label="图注", required=False, max_length=500)
    alt = forms.CharField(label="替代文字", max_length=300)

    def __init__(self, *args, choices=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["asset"].choices = [("", "从文件库选择图片"), *choices]


EvidenceSet = forms.formset_factory(EvidenceForm, extra=0, can_delete=True, max_num=30, validate_max=True)
FigureSet = forms.formset_factory(FigureForm, extra=0, can_delete=True, max_num=20, validate_max=True)


def editor(request, initial):
    values = dict(initial, authors="\n".join(initial.get("authors", [])),
                  topics="，".join(initial.get("topics", [])))
    data = request.POST if request.method == "POST" else None
    images = [(str(asset.pk), asset.name) for asset in available_assets() if asset.is_image]
    form = PaperForm(data, initial=values)
    evidence = EvidenceSet(data, initial=values.get("evidence", []), prefix="evidence")
    figures = FigureSet(data, initial=values.get("figures", []), prefix="figures", form_kwargs={"choices": images})
    return form, evidence, figures


def formset_rows(formset):
    return [{key: value for key, value in row.items() if key != "DELETE"}
            for row in formset.cleaned_data if row and not row.get("DELETE")]
