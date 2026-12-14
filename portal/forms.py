from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from .catalog import FIELDS
from .content import ensure_files, rich_html, safe_url
from .finance_strategies import (ARTICLE_LIMIT, BLOCK_LIMIT, COPY_DEFAULTS, STRATEGY_TEXT_LIMITS,
                                 clean_strategy_article, clean_strategy_html, strategy_text)
from .models import Asset


class AdminLoginForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_superuser:
            raise ValidationError("请使用管理员账号登录。")


class EditorForm(forms.Form):
    base_version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    title = forms.CharField(label="标题", max_length=240)
    summary = forms.CharField(label="简介 / 收藏理由", required=False, max_length=1000,
                              widget=forms.Textarea(attrs={"rows": 2}))
    category = forms.CharField(label="分类", max_length=100, required=False)
    tags = forms.CharField(label="标签", required=False, help_text="多个标签用逗号分隔。")
    servings = forms.CharField(label="人数 / 份量", required=False)
    duration = forms.CharField(label="烹饪用时", required=False)
    ingredients = forms.CharField(label="食材和用量", widget=forms.Textarea(attrs={"rows": 4}))
    steps = forms.CharField(label="烹饪步骤", widget=forms.Textarea(attrs={"rows": 5}))
    skill_version = forms.CharField(label="Skill 版本", required=False)
    source_url = forms.URLField(label="来源网址", assume_scheme="https", required=False)
    example = forms.CharField(label="可复制的示例", required=False, widget=forms.Textarea(attrs={"rows": 4}))
    body = forms.CharField(label="正文 / 个人笔记", required=False, widget=forms.Textarea(attrs={"rows": 8}))
    files = forms.MultipleChoiceField(label="附件", required=False, choices=())

    def __init__(self, kind, *args, **kwargs):
        super().__init__(*args, **kwargs)
        special = set().union(*FIELDS.values())
        for key in special.difference(FIELDS[kind]):
            self.fields.pop(key, None)
        if kind == "bookmarks":
            self.fields["source_url"].required = True
        self.fields["files"].choices = [(str(a.pk), a.name) for a in Asset.objects.filter(archived=False).order_by("name")]

    def clean_body(self):
        return rich_html(self.cleaned_data["body"])

    def clean_source_url(self):
        value = self.cleaned_data["source_url"]
        if value and not safe_url(value):
            raise ValidationError("请输入 HTTP 或 HTTPS 网址。")
        return value

    def clean(self):
        data = super().clean()
        ensure_files(data)
        return data

    def payload(self):
        return {k: v for k, v in self.cleaned_data.items() if k != "base_version"}


class StrategyMetadataForm(forms.Form):
    base_version = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    title = forms.CharField(label="标题", max_length=STRATEGY_TEXT_LIMITS["title"])
    summary = forms.CharField(label="目录摘要", max_length=STRATEGY_TEXT_LIMITS["summary"], widget=forms.Textarea(attrs={"rows": 2}))
    intro = forms.CharField(label="文章导语", max_length=STRATEGY_TEXT_LIMITS["intro"], widget=forms.Textarea(attrs={"rows": 3}))

    def payload(self):
        return {name: self.cleaned_data[name] for name in STRATEGY_TEXT_LIMITS}


class StrategyForm(StrategyMetadataForm):
    def __init__(self, slug, snapshot, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.original = (snapshot or {}).get("strategy_blocks", {})
        self.defaults = COPY_DEFAULTS[slug]["blocks"]
        self.initial.update(strategy_text(slug, snapshot))
        groups = {}
        for key, meta in self.defaults.items():
            name = "copy_" + key
            self.fields[name] = forms.CharField(label=meta["label"], required=False, max_length=BLOCK_LIMIT,
                                               widget=forms.Textarea(attrs={"rows": 5}))
            self.initial[name] = self.original.get(key, meta["html"])
            groups.setdefault(meta["section"], []).append(self[name])
        self.sections = groups.items()

    def clean(self):
        data = super().clean()
        overrides = dict(self.original)
        for key, default in self.defaults.items():
            name = "copy_" + key
            if name not in self.data or name not in data:
                continue
            try:
                value = clean_strategy_html(data[name])
            except ValidationError as exc:
                self.add_error(name, exc)
                continue
            if value == rich_html(default["html"]).strip():
                overrides.pop(key, None)
            else:
                overrides[key] = value
        data["strategy_blocks"] = overrides
        return data

    def payload(self):
        return {**super().payload(), "strategy_blocks": self.cleaned_data["strategy_blocks"]}


class StrategyArticleForm(StrategyMetadataForm):
    body = forms.CharField(label="正文", max_length=ARTICLE_LIMIT, widget=forms.Textarea(attrs={"rows": 14}))

    def clean_body(self):
        return clean_strategy_article(self.cleaned_data["body"])

    def payload(self):
        return {**super().payload(), "strategy_body": self.cleaned_data["body"]}


class AssetForm(forms.Form):
    file = forms.FileField(label="选择文件")
    label = forms.CharField(label="文件名（可选）", required=False, max_length=240)
    category = forms.CharField(label="分类", required=False, max_length=100)
