from uuid import uuid4

from django import forms
from django.conf import settings

from .forms import EditorForm
from .models import Asset, Record
from .recipe_data import UNITS, legacy_recipe, taxonomy_terms, uuid_string, validate_recipe
from .recipe_import import canonical_url


class RecipeImageForm(forms.Form):
    image = forms.ImageField(
        error_messages={"required": "请选择或粘贴一张图片。", "invalid_image": "无法读取这张图片。"},
    )

    def clean_image(self):
        upload = self.cleaned_data["image"]
        if upload.size > settings.MAX_ASSET_BYTES:
            raise forms.ValidationError("单张图片最多 32 MB。")
        if upload.image.format not in {"PNG", "JPEG", "GIF", "WEBP"}:
            raise forms.ValidationError("请使用 PNG、JPEG、GIF 或 WebP 图片。")
        return upload


class RecipeForm(EditorForm):
    menu_only = forms.BooleanField(label="作为菜单条目展示，做法稍后补充", required=False)
    serving_unit = forms.CharField(label="份量单位", max_length=12, required=False)
    servings = forms.IntegerField(label="基准份量", min_value=1, max_value=99, required=False)
    serving_text = forms.CharField(label="份量说明", max_length=100, required=False)
    prep = forms.IntegerField(label="准备（分钟）", min_value=1, max_value=9999, required=False)
    cook = forms.IntegerField(label="烹饪（分钟）", min_value=1, max_value=9999, required=False)
    total = forms.IntegerField(label="总用时（分钟）", min_value=1, max_value=9999, required=False)
    time_note = forms.CharField(label="用时说明", max_length=300, required=False)
    cover = forms.ChoiceField(label="封面", choices=(), required=False,
                             widget=forms.Select(attrs={"data-recipe-select": "", "data-recipe-asset-options": ""}))
    source_url = forms.URLField(label="原文网址", assume_scheme="https", max_length=2000, required=False)
    source_name = forms.CharField(label="来源或作者", max_length=160, required=False)
    canonical_url = forms.CharField(max_length=2000, required=False, widget=forms.HiddenInput)
    imported = forms.BooleanField(label="含外部来源内容", required=False)
    public_use = forms.BooleanField(label="已确认引用内容可公开使用", required=False)

    def __init__(self, *args, images, **kwargs):
        super().__init__("recipes", *args, **kwargs)
        for key in ("ingredients", "steps", "duration"):
            self.fields.pop(key)
        self.fields["body"].label = "小贴士"
        self.fields["title"].label = "菜名"
        self.fields["summary"].label = "简介"
        self.fields["cover"].choices = images
        self.fields["files"].widget.attrs.update({"data-recipe-select": "", "data-recipe-asset-options": ""})
        for name in ("category", "tags"):
            self.fields[name].widget.attrs["data-taxonomy-value"] = ""
        self.fields["category"].help_text = "多个分类用逗号分隔。"
        self.order_fields(("title", "summary", "category", "tags", "servings", "serving_unit",
                           "serving_text", "prep", "cook", "total", "time_note", "cover",
                           "source_url", "source_name", "imported", "public_use", "files", "body"))

    def clean_source_url(self):
        value = super().clean_source_url()
        if value:
            try:
                canonical_url(value)
            except ValueError as exc:
                raise forms.ValidationError(str(exc)) from exc
        return value

    def clean_category(self):
        return "、".join(taxonomy_terms(self.cleaned_data["category"]))

    def clean_tags(self):
        return "、".join(taxonomy_terms(self.cleaned_data["tags"]))

    def recipe_payload(self, ingredients, steps):
        data = self.payload()
        if not data["menu_only"]:
            data.pop("menu_only")
        recipe = {name: data.pop(name) for name in ("servings", "serving_unit", "serving_text", "prep",
                  "cook", "total", "time_note", "cover", "source_url", "source_name", "imported", "public_use")}
        resolved = data.pop("canonical_url")
        try:
            canonical = canonical_url(resolved or recipe["source_url"]) if recipe["source_url"] else ""
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc
        recipe.update(schema=2, ingredients=rows(ingredients), steps=rows(steps), canonical_url=canonical)
        data["recipe"] = recipe
        validate_recipe(data)
        return data


class IngredientForm(forms.Form):
    id = forms.CharField(widget=forms.HiddenInput, required=False)
    raw = forms.CharField(label="原文或备注", max_length=500, required=False, strip=False)
    name = forms.CharField(label="食材名称", max_length=100, required=False)
    amount = forms.CharField(label="数量", max_length=32, required=False, help_text="例如 1/2")
    unit = forms.ChoiceField(label="单位", required=False, choices=[("", "—"), *((k, k) for k in UNITS)],
                            widget=forms.Select(attrs={"data-recipe-select": ""}))
    group = forms.CharField(label="分组", required=False, max_length=80)
    optional = forms.BooleanField(label="可选", required=False)


class StepForm(forms.Form):
    id = forms.CharField(widget=forms.HiddenInput, required=False)
    text = forms.CharField(label="做法", max_length=4000, widget=forms.Textarea(attrs={"rows": 2}), strip=False)
    seconds = forms.IntegerField(label="建议计时（秒）", min_value=1, max_value=86400, required=False)
    image = forms.ChoiceField(label="步骤图片", choices=(), required=False,
                             widget=forms.Select(attrs={"data-recipe-select": "", "data-recipe-asset-options": ""}))

    def __init__(self, *args, images, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["image"].choices = images


Ingredients = forms.formset_factory(IngredientForm, extra=1, max_num=100, validate_max=True,
                                    absolute_max=101, can_delete=True, can_order=True)
Steps = forms.formset_factory(StepForm, extra=1, max_num=100, validate_max=True,
                              absolute_max=101, can_delete=True, can_order=True)


def editor(request, initial):
    recipe = initial.get("recipe") or legacy_recipe(initial)
    images = [("", "无"), *((str(asset.pk), asset.name) for asset in
                            Asset.objects.filter(archived=False).order_by("name") if asset.is_image)]
    post = request.POST if request.method == "POST" else None
    form = RecipeForm(post, initial={**initial, **recipe}, images=images)
    ingredients = Ingredients(post, prefix="ingredient", initial=recipe["ingredients"])
    steps = Steps(post, prefix="step", initial=recipe["steps"], form_kwargs={"images": images})
    return form, ingredients, steps


def taxonomy_options():
    categories, tags = [], []
    for draft_category, draft_tag, live_category, live_tag in Record.objects.filter(
        kind="recipes", deleted=False
    ).values_list("draft__category", "draft__tags", "live__category", "live__tags"):
        categories.extend((draft_category or "", live_category or ""))
        tags.extend((draft_tag or "", live_tag or ""))
    return {key: sorted(taxonomy_terms("、".join(values))) for key, values in (
        ("categories", categories), ("tags", tags),
    )}


def rows(formset):
    prepared = []
    for form in formset.ordered_forms:
        row = {key: value for key, value in form.cleaned_data.items() if key not in {"ORDER", "DELETE"}}
        if row.get("id") and not uuid_string(row["id"]):
            raise forms.ValidationError("行编号无效，请重新打开编辑页。")
        row["id"] = row.get("id") or str(uuid4())
        prepared.append(row)
    return prepared
