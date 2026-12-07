import uuid
from django.db import models


class Record(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=24, db_index=True)
    title = models.CharField(max_length=240)
    draft = models.JSONField(default=dict)
    live = models.JSONField(null=True)
    deleted = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=0)
    remote_version = models.PositiveIntegerField(default=0)
    updated = models.DateTimeField(auto_now=True)
    live_updated = models.DateTimeField(null=True)

    def snapshot(self):
        return {"id": str(self.pk), "kind": self.kind, "draft": self.draft,
                "live": self.live, "deleted": self.deleted}


class Revision(models.Model):
    record = models.ForeignKey(Record, on_delete=models.CASCADE)
    number = models.PositiveIntegerField()
    title = models.CharField(max_length=240)
    data = models.JSONField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["record", "number"], name="one_revision_number")]


class PaperNotesGuide(models.Model):
    source_url = models.URLField(max_length=600, primary_key=True)
    origin_url = models.URLField(max_length=600, blank=True)
    revision = models.CharField(max_length=40, blank=True)
    source_digest = models.CharField(max_length=64)
    intro = models.TextField(blank=True)
    sections = models.JSONField(default=list)


class Asset(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=240)
    category = models.CharField(max_length=100, blank=True)
    digest = models.CharField(max_length=64, db_index=True)
    size = models.PositiveBigIntegerField()
    mime = models.CharField(max_length=80, default="application/octet-stream")
    archived = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    @property
    def is_image(self):
        return self.mime in {"image/png", "image/jpeg", "image/webp", "image/gif"}


class Change(models.Model):
    record = models.ForeignKey(Record, on_delete=models.CASCADE)
    version = models.PositiveIntegerField()
    data = models.JSONField()


class Operation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4)
    record = models.ForeignKey(Record, on_delete=models.CASCADE)
    seq = models.PositiveIntegerField()
    action = models.CharField(max_length=16)
    data = models.JSONField()
    state = models.CharField(max_length=16, default="pending")
    base = models.PositiveIntegerField(null=True)
    remote = models.JSONField(null=True)
    message = models.TextField(blank=True)

    @property
    def local(self):
        return self.data["draft"]


class Receipt(models.Model):
    id = models.UUIDField(primary_key=True)
    result = models.JSONField()


class SyncState(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1)
    epoch = models.UUIDField(default=uuid.uuid4)
    remote_epoch = models.CharField(max_length=40, blank=True)
    cursor = models.PositiveBigIntegerField(default=0)
    paused = models.BooleanField(default=False)
    message = models.TextField(blank=True)
    last_sync = models.DateTimeField(null=True)
