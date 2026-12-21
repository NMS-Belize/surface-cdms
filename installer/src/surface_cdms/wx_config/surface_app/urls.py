from django.urls import path
from surface_app import views, backups, countries


urlpatterns = [
    path("recover/<str:task_id>/", views.recover, name="recover-installation"),
    path("branding/<str:code>/<str:name>.png", countries.preview, name="country-preview"),
    path("backups/<str:source>/", backups.files, name="backup-files"),
    path("previous/<str:task_id>/", views.retained, name="retained"),
    path("preflight/", views.preflight, name="installer-preflight"),
    path('', views.configure_surface, name='configure_surface'),
    path('config-complete/<str:task_id>/', views.config_complete, name='config-complete'),
    path('task-status/<str:task_id>/', views.task_status, name='task-status'),
    path('gen-key/', views.gen_encrypt_key, name='gen-surface-encrypt-key'),
    path('gen-sec-key/', views.gen_secret_key, name='gen-surface-secret-key'),
    path('gen-pwd/', views.gen_db_pwd, name='gen-surface-database-password'),
    path('retr-details/', views.retr_country_details, name='retrieve-country-details'),
    path('test-ftp/', backups.files, {"source":"test"}, name='test-ftp-connection'),
    # path('retry-config/', views.retry_config, name='retry-config'),
]