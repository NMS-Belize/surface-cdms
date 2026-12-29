from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("surface_app", "0002_ansiblerun_current_task_ansiblerun_finished_at_and_more")]
    operations = [
        migrations.AddField(model_name="ansiblerun", name="task_plan", field=models.JSONField(default=dict)),
        migrations.AddField(model_name="ansiblerun", name="resuming", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="ansiblerun", name="docker_access", field=models.CharField(default="", max_length=12)),
        migrations.AddField(model_name="ansiblerun", name="django_debug", field=models.BooleanField(default=False)),
    ]
