import uuid
from django.db import transaction
from django.conf import settings

from .content import write


@transaction.atomic
def seed_demo():
    flag = settings.DATA_ROOT / "demo-initialized"
    if flag.exists():
        return
    from .models import Record
    demos = [
        ("recipes", {"title": "番茄炒蛋", "summary": "先炒蛋再炒出番茄汁，适合两个人的快手菜。",
          "category": "家常菜", "tags": "快手菜、下饭", "servings": "2 人", "duration": "15 分钟",
          "ingredients": "番茄 2 个\n鸡蛋 3 个\n盐 约 2 克\n食用油 1 汤匙",
          "steps": "1. 番茄切块，鸡蛋加一小撮盐打散。\n2. 热锅炒蛋，刚凝固时盛出。\n3. 炒软番茄，倒回鸡蛋，翻匀调味。",
          "body": "<p>想多留一点汤汁，可以在番茄变软后加两勺水。</p>"}),
        ("skills", {"title": "把会议笔记整理成待办", "category": "工作方法", "tags": "文档、总结",
          "summary": "从零散记录中提取决定、负责人和截止时间。", "skill_version": "1.0",
          "example": "请根据以下会议笔记，用表格整理任务、负责人和截止日期。原文没有提供的信息标为待确认。", "body": "<p>先贴入原始笔记，检查结果中每一个负责人是否有原文依据。</p>"}),
        ("bookmarks", {"title": "Django 官方文档", "category": "开发工具", "tags": "Python、参考资料",
          "summary": "查找模型、表单和数据库迁移的用法。", "source_url": "https://docs.djangoproject.com/zh-hans/5.2/"}),
        ("documents", {"title": "我的第一篇工作笔记", "category": "使用示例", "tags": "笔记",
          "summary": "一篇可以在测试后台自由编辑和撤回的示例文档。", "body": "<h2>本周记录</h2><p>把正在尝试的做法写下来，下一次从这里继续。</p>"}),
    ]
    for kind, draft in demos:
        key = uuid.uuid5(uuid.NAMESPACE_URL, "personalos:demo:" + kind)
        if not Record.objects.filter(pk=key).exists():
            data = {"summary": "", "files": [], "body": "", **draft}
            write(key, kind, data, data, False, 0, "publish")
    transaction.on_commit(lambda: flag.touch())
