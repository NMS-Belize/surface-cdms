from django.db import models

class InstallType(models.Model):
    INSTALL_CHOICES = [
        # ('remote', 'Remote'),
        ('local', 'Local'),
    ]
    install_type = models.CharField(max_length=6, choices=INSTALL_CHOICES)

    def __str__(self):
        return self.install_type
    
class AnsibleRun(models.Model):
    task_id = models.CharField(max_length=255, unique=True)
    status = models.CharField(max_length=50, default='PENDING')
    task_plan = models.JSONField(default=dict)
    resuming = models.BooleanField(default=False)
    docker_access = models.CharField(default="", max_length=12)
    django_debug = models.BooleanField(default=False)
    process_id = models.PositiveIntegerField(null=True)
    current_task = models.TextField(blank=True, default="")
    last_heartbeat_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    port = models.PositiveIntegerField(default=8080)
    output = models.TextField(blank=True, null=True)
    started_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

class AnsibleEvent(models.Model):
    run = models.ForeignKey(AnsibleRun, related_name='events', on_delete=models.CASCADE)
    event_type = models.CharField(max_length=50)
    host = models.CharField(max_length=255, blank=True, null=True)
    task = models.CharField(max_length=255, blank=True, null=True)
    stdout = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)