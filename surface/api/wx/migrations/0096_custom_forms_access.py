from django.db import migrations


def register(apps, schema_editor):
    db = schema_editor.connection.alias
    Category = apps.get_model('wx', 'WxPermissionCategory')
    Page = apps.get_model('wx', 'WxPermissionPages')
    category = Category.objects.using(db).filter(name='DATA').first()
    if category:
        Page.objects.using(db).get_or_create(url_name='custom-forms', defaults={
            'name': 'Custom Forms', 'category_id': category.pk,
            'description': 'Capture observations through active custom forms.'})


class Migration(migrations.Migration):
    dependencies = [('wx', '0095_capture_forms')]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
