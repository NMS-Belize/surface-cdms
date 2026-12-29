// English | Spanish | French. Vue resolves labels reactively when the language changes.
// Paths, inputs, credentials, logs and literal confirmation phrases stay intact.
(() => {
  const strings = `
Demo|Demostración|Démonstration
Demo installation|Instalación de demostración|Installation de démonstration
Demo uses a world map, UTC and demo fixtures. No country setup is needed. Some features may not work.|La demostración utiliza un mapa mundial, UTC y elementos de demostración. No es necesario realizar ninguna configuración por país. Es posible que algunas funciones no estén operativas.|La démonstration utilise une carte du monde, le temps universel coordonné (UTC) et des données de démonstration. Aucune configuration par pays n’est requise. Certaines fonctionnalités pourraient ne pas fonctionner.
World map · UTC · Create administrator and load demo fixtures|Mapa mundial · UTC · Crear administrador y cargar datos de demostración|Carte du monde · UTC · Créer un administrateur et charger les données de démonstration
Replace the symbolic link with a regular file.|Reemplaza el enlace simbólico por un archivo normal.|Remplacez le lien symbolique par un fichier ordinaire.
File missing. Check the folder and filename.|Archivo ausente. Revisa la carpeta y el nombre.|Fichier manquant. Vérifiez le dossier et le nom du fichier.
File is empty.|El archivo está vacío.|Le fichier est vide.
Git LFS pointer found. Run git lfs pull in the repository.|Puntero Git LFS detectado. Ejecuta git lfs pull en el repositorio.|Pointeur Git LFS détecté. Exécutez git lfs pull dans le dépôt.
Use a valid PNG up to 8 MiB.|Usa un PNG válido de hasta 8 MiB.|Utilisez un PNG valide de 8 Mio maximum.
GeoJSON features missing.|Faltan objetos geográficos en el GeoJSON.|Objets géographiques absents du GeoJSON.
Expected a non-empty JSON array.|Se requiere una lista JSON no vacía.|Un tableau JSON non vide est requis.
Invalid JSON at the indicated line and column.|JSON no válido en la línea y columna indicadas.|JSON invalide à la ligne et colonne indiquées.
Use UTF-8 encoding.|Usa la codificación UTF-8.|Utilisez le codage UTF-8.
Cannot read file. Check permissions.|No se puede leer el archivo. Revisa los permisos.|Lecture impossible. Vérifiez les permissions.
Check the timezone, coordinates and map settings.|Revisa la zona horaria, las coordenadas y el mapa.|Vérifiez le fuseau horaire, les coordonnées et la carte.
World map and demo fixtures available.|Mapa mundial y datos de demostración disponibles.|Carte du monde et données de démonstration disponibles.
Why enter these details again?|¿Por qué debo ingresar estos datos de nuevo?|Pourquoi saisir à nouveau ces informations ?
You requested a new administrator. The installation paused before SURFACE checked the username or created the account.|Solicitaste un nuevo administrador. La instalación se pausó antes de que SURFACE verificara el nombre de usuario o creara la cuenta.|Vous avez demandé la création d’un administrateur. L’installation a été suspendue avant que SURFACE vérifie le nom d’utilisateur ou crée le compte.
For security, the installer cleared the administrator password when it paused. Enter the account details again or continue with existing accounts.|Por seguridad, el instalador borró la contraseña del administrador al pausarse. Ingresa de nuevo los datos de la cuenta o continúa con las cuentas existentes.|Par sécurité, l’assistant a effacé le mot de passe administrateur lors de la pause. Saisissez à nouveau les informations du compte ou utilisez les comptes existants.
That username is already in use. Choose another or continue with existing accounts. The existing account is unchanged.|Ese usuario ya existe. Elige otro o continúa con las cuentas existentes. La cuenta existente no se modificó.|Ce nom d’utilisateur est déjà pris. Choisissez-en un autre ou utilisez les comptes existants. Le compte existant reste inchangé.
Enter your sudo password to authorize this step. The installer does not save it for recovery.|Ingresa tu contraseña de sudo para autorizar este paso. El instalador no la guarda para la recuperación.|Saisissez votre mot de passe sudo pour autoriser cette étape. L’assistant ne le conserve pas pour la reprise.
Show password|Mostrar contraseña|Afficher le mot de passe
Hide password|Ocultar contraseña|Masquer le mot de passe
Administrator setup|Configuración del administrador|Configuration de l’administrateur
Enter new administrator details or continue with existing accounts.|Ingresa los datos del nuevo administrador o continúa con las cuentas existentes.|Saisissez les informations du nouvel administrateur ou conservez les comptes existants.
Migrations and static file collection are complete.|Se completaron las migraciones y la recopilación de archivos estáticos.|Les migrations et la collecte des fichiers statiques sont terminées.
Paused|En pausa|En pause
Only the latest verified restore can be resumed.|Solo se puede reanudar la última restauración verificada.|Seule la dernière restauration vérifiée peut être reprise.
Installation paused|Instalación en pausa|Installation en pause
Resume installation|Reanudar instalación|Reprendre l’installation
Start new installation|Nueva instalación|Nouvelle installation
Start over and give up this recovery when a new run begins.|Renunciar a esta recuperación al iniciar otra instalación.|Abandonner cette reprise au démarrage d’une nouvelle installation.
Administrator username already exists.|Ese nombre de administrador ya existe.|Ce nom d’administrateur existe déjà.
Choose a different username or continue with existing accounts.|Elige otro usuario o continúa con las cuentas existentes.|Choisissez un autre nom ou conservez les comptes existants.
Create a new administrator|Crear otro administrador|Créer un administrateur
Continue without creating an administrator|Continuar sin crear un administrador|Continuer sans créer d’administrateur
New administrator password|Contraseña del nuevo administrador|Mot de passe du nouvel administrateur
Username|Nombre de usuario|Nom d’utilisateur
Email address|Correo electrónico|Adresse e-mail
Confirm password|Confirmar contraseña|Confirmer le mot de passe
Sudo authorization failed. Check your sudo password and try again.|Falló la autorización de sudo. Verifica tu contraseña de sudo e inténtalo de nuevo.|Échec de l’autorisation sudo. Vérifiez votre mot de passe sudo et réessayez.
Check the username, email and matching passwords.|Revisa el usuario, correo y contraseñas.|Vérifiez le nom, l’adresse e-mail et les mots de passe.
Try another port|Probar otro puerto|Essayer un autre port
Correct the migration, then resume installation.|Corrige la migración y reanuda la instalación.|Corrigez la migration puis reprenez l’installation.
To resume from the terminal, exit and run|Para reanudar desde la terminal, sal y ejecuta|Pour reprendre depuis le terminal, quittez puis exécutez
The restored database will be checked before continuing.|Se verificará la base restaurada antes de continuar.|La base restaurée sera vérifiée avant de continuer.
Another operation is in progress.|Otra operación está en curso.|Une autre opération est en cours.
This installation is no longer current.|Esta instalación ya no es la actual.|Cette installation n’est plus la plus récente.
Workspace unavailable. Restart the wizard.|Espacio no disponible. Reinicia el asistente.|Espace indisponible. Redémarrez l’assistant.
Choose how to continue.|Elige cómo continuar.|Choisissez comment continuer.
Check installation status before trying again.|Revisa el estado de instalación antes de volver a intentarlo.|Vérifiez l’état de l’installation avant de réessayer.
Docker group access was requested.|Se solicitó acceso al grupo Docker.|L’accès au groupe Docker a été demandé.
Django debug is enabled.|La depuración de Django está habilitada.|Le débogage Django est activé.
Could not verify the deployment or prepare the workspace. Check Docker and the original database.|No se pudo verificar la instalación o preparar el entorno. Revisa Docker y la base original.|Impossible de vérifier l’installation ou de préparer l’environnement. Vérifiez Docker et la base d’origine.
Pending|Pendiente|En attente
Complete|Completo|Terminé
Version|Versión|Version
Application address|Dirección de la aplicación|Adresse de l’application
Database|Base de datos|Base de données
Restored|Restaurada|Restaurée
Docker group access applies to every container on this computer.|El acceso al grupo Docker se aplica a todos los contenedores del equipo.|Le groupe Docker donne accès à tous les conteneurs de cet ordinateur.
This changes Django in the installed API. The installer has a separate development mode.|Esto afecta a Django en la API instalada. El instalador tiene su propio modo de desarrollo.|Ce réglage concerne Django dans l’API installée. Le programme d’installation dispose de son propre mode de développement.
Keep the original encryption key with your backup. A new key cannot read previously encrypted values.|Conserva la clave de cifrado original con la copia. Una clave nueva no puede descifrar los datos anteriores.|Conservez la clé de chiffrement d’origine avec la sauvegarde. Une nouvelle clé ne peut pas déchiffrer les anciennes valeurs.
Enter the WIS2 topic assigned to your organization. Confirm the suggested value before publishing.|Introduce el tema WIS2 asignado a tu organización. Verifica el valor sugerido antes de publicar.|Saisissez la rubrique WIS2 attribuée à votre organisation. Vérifiez la valeur proposée avant de publier.
Only folders and .tar.gz backup files are shown.|Solo se muestran carpetas y copias de seguridad .tar.gz.|Seuls les dossiers et les sauvegardes .tar.gz sont affichés.
FTP login successful.|Conexión FTP exitosa.|Connexion FTP réussie.
FTP login rejected.|El servidor FTP rechazó las credenciales.|Identifiants FTP refusés.
FTP connection failed.|Falló la conexión FTP.|Échec de la connexion FTP.
Enter the FTP host, port, username and password.|Introduce el servidor FTP, puerto, usuario y contraseña.|Saisissez le serveur FTP, le port, le nom d’utilisateur et le mot de passe.
Check the FTP address, port, credentials and path. Enter a path manually if listing is unsupported.|Comprueba la dirección FTP, el puerto, las credenciales y la ruta. Escribe la ruta si no puedes ver los archivos.|Vérifiez l’adresse FTP, le port, les identifiants et le chemin. Saisissez le chemin si la liste est indisponible.
All locations|Todas las ubicaciones|Tous les lieux
Map view|Vista del mapa|Vue de la carte
Choose a location on the map or search by name or code.|Elige un lugar en el mapa o busca por nombre o código.|Choisissez un lieu sur la carte ou recherchez son nom ou son code.
Select a numbered group to zoom in.|Selecciona un grupo numerado para acercarte.|Sélectionnez un groupe numéroté pour zoomer.
Confirmation phrase|Frase de confirmación|Phrase de confirmation
Spatial boundaries|Límites geográficos|Limites géographiques
Installation directory|Directorio de instalación|Répertoire d’installation
Edit|Editar|Modifier
WIS2 topic hierarchy|Jerarquía de temas WIS2|Hiérarchie des rubriques WIS2
Enter a WIS2 topic without spaces or environment syntax.|Introduce un tema WIS2 sin espacios ni sintaxis de entorno.|Saisissez une rubrique WIS2 sans espaces ni syntaxe d’environnement.
Estimated by task count, including skipped steps.|Estimación por tareas, incluidas las omitidas.|Estimation par tâche, y compris les étapes ignorées.
Correct the migration, then run surface install --resume.|Corrige la migración y ejecuta surface install --resume.|Corrigez la migration puis lancez surface install --resume.
Toggle log theme|Cambiar tema del registro|Changer le thème du journal
Could not generate the value. Try again.|No se pudo generar el valor. Vuelve a intentarlo.|Impossible de générer la valeur. Réessayez.
Resuming SURFACE installation|Reanudando la instalación de SURFACE|Reprise de l’installation de SURFACE
Docker access|Acceso a Docker|Accès à Docker
Allow Docker without sudo|Permitir Docker sin sudo|Autoriser Docker sans sudo
Grants root-level access on this host. Sign out and back in after installation.|Concede acceso de administrador en este equipo. Cierra y vuelve a iniciar sesión después de instalar.|Accorde les droits root sur cet hôte. Déconnectez-vous puis reconnectez-vous après l’installation.
Application debug mode|Depuración de la aplicación|Débogage de l’application
Development only. Error pages can expose settings and sensitive data. Keep off in production.|Solo para desarrollo. Los errores pueden exponer la configuración y datos sensibles. Desactiva esta opción en producción.|Développement uniquement. Les erreurs peuvent révéler des paramètres et des données sensibles. Désactivez en production.
Debug mode is enabled for SURFACE.|La depuración está activa en SURFACE.|Le débogage est activé pour SURFACE.
Sign out and back in to use Docker without sudo.|Cierra y vuelve a iniciar sesión para usar Docker sin sudo.|Déconnectez-vous puis reconnectez-vous pour utiliser Docker sans sudo.
Docker access is already active.|El acceso a Docker ya está activo.|L’accès à Docker est déjà actif.
Docker group access was not granted. Continue using sudo.|No se concedió acceso al grupo Docker. Sigue usando sudo.|L’accès au groupe Docker n’a pas été accordé. Continuez à utiliser sudo.
Enabled|Activado|Activé
Disabled|Desactivado|Désactivé
Requested|Solicitado|Demandé
No change|Sin cambios|Aucun changement
Security|Seguridad|Sécurité
Country|País|Pays
Summary|Resumen|Résumé
Back|Atrás|Retour
Next|Siguiente|Suivant
Administrator passwords must match.|Las contraseñas deben coincidir.|Les mots de passe doivent correspondre.
Generate|Generar|Générer
Restore from|Restaurar desde|Restaurer depuis
Keep existing accounts|Conservar cuentas existentes|Conserver les comptes existants
Add administrator|Añadir administrador|Ajouter un administrateur
No fixtures will be loaded automatically.|No se cargarán datos iniciales automáticamente.|Aucune donnée initiale ne sera chargée automatiquement.
No files found|No se encontraron archivos|Aucun fichier trouvé
Check the original settings file.|Verifica el archivo de configuración original.|Vérifiez le fichier de configuration d’origine.

Next steps|Próximos pasos|Prochaines étapes
The restored database is paused before application startup. Keep your backup and the database container.|La instalación está en pausa antes de iniciar la aplicación. Conserva la copia de seguridad y el contenedor de la base de datos.|L’installation est suspendue avant le démarrage de l’application. Conservez la sauvegarde et le conteneur de la base de données.
Review the failed step and correct the migration. Exit this wizard, then run|Revisa el paso fallido y corrige la migración. Sal del asistente y ejecuta|Vérifiez l’étape en échec et corrigez la migration. Quittez cet assistant et lancez
Recovery checks the database again without extracting the backup or loading fixtures.|La recuperación vuelve a comprobar la base de datos sin extraer la copia ni cargar datos iniciales.|La reprise vérifie à nouveau la base sans extraire la sauvegarde ni charger les données initiales.
Cancel installation?|¿Cancelar la instalación?|Annuler l’installation ?
The installer will stop. Changes already made will remain on this machine.|El instalador se detendrá. Los cambios realizados permanecerán en este equipo.|Le programme d’installation va s’arrêter. Les modifications déjà effectuées seront conservées sur cet ordinateur.
Keep installing|Continuar instalación|Continuer l’installation
Choose from this computer|Elegir desde este equipo|Choisir sur cet ordinateur
Choose an .env file|Seleccionar un archivo .env|Choisir un fichier .env
Find a folder or .env file|Buscar una carpeta o archivo .env|Chercher un dossier ou fichier .env
Use settings|Usar configuración|Utiliser les paramètres
No matching folders or .env files.|No hay carpetas ni archivos .env coincidentes.|Aucun dossier ou fichier .env correspondant.
Select the original .env file for this backup or enter the three values below. Only the database password, secret key and encryption key are imported.|Selecciona el archivo .env original o introduce los tres valores. Solo se importan la contraseña de la base de datos, la clave secreta y la clave de cifrado.|Sélectionnez le fichier .env d’origine ou saisissez les trois valeurs. Seuls le mot de passe de la base, la clé secrète et la clé de chiffrement sont importés.
Could not read the .env file. Check the file or enter the values manually.|No se pudo leer .env. Revisa el archivo o introduce los valores manualmente.|Impossible de lire .env. Vérifiez le fichier ou saisissez les valeurs manuellement.
Administrator credentials verified in the running application. Sign in with your username.|Credenciales de administrador verificadas en la aplicación. Inicia sesión con tu nombre de usuario.|Identifiants administrateur vérifiés dans l’application. Connectez-vous avec votre nom d’utilisateur.
Check that the new administrator username is unique and the email address is valid.|Verifica que el nombre de usuario sea único y el correo válido.|Vérifiez que le nom d’utilisateur est unique et que l’adresse électronique est valide.
SURFACE is running, but administrator verification failed. Check the account before retrying.|SURFACE está en ejecución, pero falló la verificación del administrador. Revisa la cuenta antes de reintentar.|SURFACE fonctionne, mais la vérification du compte administrateur a échoué. Vérifiez le compte avant de réessayer.
Elapsed|Tiempo transcurrido|Durée
Tasks processed|Tareas procesadas|Tâches traitées
Worker update delayed. Checking again…|Actualización demorada. Comprobando de nuevo…|Mise à jour retardée. Nouvelle vérification…
Last step|Último paso|Dernière étape
Failed step|Paso fallido|Étape en échec
Download log|Descargar registro|Télécharger le journal
Review settings|Revisar configuración|Vérifier les paramètres
Check for partial changes before retrying. Run|Comprueba si hay cambios parciales antes de reintentar. Ejecuta|Vérifiez les modifications partielles avant de réessayer. Exécutez
to locate retained installations.|para localizar las instalaciones conservadas.|pour retrouver les installations conservées.
Exit and run|Sal y ejecuta|Quittez et exécutez
to authenticate again.|para volver a autenticarte.|pour vous authentifier à nouveau.
Review saved settings, re-enter credentials and repeat system checks. A retry starts from the beginning.|Revisa la configuración guardada, vuelve a introducir las credenciales y repite las comprobaciones. El proceso comenzará desde el principio.|Vérifiez les paramètres enregistrés, saisissez vos identifiants et relancez les vérifications. La procédure reprendra depuis le début.
Check migration history and dependencies on a backup copy. Avoid forcing migrations or loading fixtures.|Revisa el historial y las dependencias en una copia del respaldo. Evita forzar migraciones o cargar datos iniciales.|Vérifiez l’historique et les dépendances sur une copie de sauvegarde. Évitez de forcer les migrations ou de charger les données initiales.
Check the database credentials against the original .env file.|Comprueba las credenciales de la base de datos con el archivo .env original.|Vérifiez les identifiants de la base dans le fichier .env d’origine.
Verify the backup, available disk space and PostgreSQL readiness.|Verifica el respaldo, el espacio libre y la disponibilidad de PostgreSQL.|Vérifiez la sauvegarde, l’espace libre et la disponibilité de PostgreSQL.
Check the application port and service logs. SURFACE may already be running.|Verifica el puerto y los registros de los servicios. SURFACE podría estar en ejecución.|Vérifiez le port et les journaux des services. SURFACE fonctionne peut-être déjà.
Check Docker Engine and Compose before retrying.|Revisa Docker Engine y Compose antes de reintentar.|Vérifiez Docker Engine et Compose avant de réessayer.
Check the initial data script and country fixtures.|Revisa el script de datos iniciales y los datos del país.|Vérifiez le script de chargement initial et les données du pays.
Check whether the previous services stopped and their ports are free.|Comprueba si los servicios anteriores se detuvieron y sus puertos están libres.|Vérifiez que les anciens services sont arrêtés et leurs ports libres.
Review the last task and the installation log.|Revisa la última tarea y el registro de instalación.|Vérifiez la dernière tâche et le journal d’installation.
Database restoration completed successfully|Base de datos restaurada correctamente|Restauration de la base de données réussie
Your database is up to date. All required migrations are complete.|La base de datos está actualizada. Se completaron todas las migraciones necesarias.|La base de données est à jour. Toutes les migrations nécessaires sont terminées.
Initial and country-specific fixtures were skipped to preserve your existing configuration.|Se omitieron los datos iniciales y los específicos del país para conservar la configuración existente.|Les données initiales et celles propres au pays ont été ignorées pour conserver votre configuration.
Additional reference data introduced in this version may require manual installation.|Es posible que deba instalar manualmente los nuevos datos de referencia de esta versión.|Les nouvelles données de référence de cette version peuvent nécessiter une installation manuelle.
Selected country|País seleccionado|Pays sélectionné
Zoom in|Acercar|Zoom avant
Zoom out|Alejar|Zoom arrière
Map of supported countries|Mapa de países disponibles|Carte des pays disponibles
Base map unavailable. Markers are still selectable.|Mapa base no disponible. Puedes seleccionar los marcadores.|Fond de carte indisponible. Les repères restent accessibles.
Choose a backup|Elegir una copia|Choisir une sauvegarde
This server|Este servidor|Ce serveur
FTP server|Servidor FTP|Serveur FTP
Find a folder or backup|Buscar carpeta o copia|Rechercher un dossier ou une sauvegarde
Use backup|Usar copia|Utiliser la sauvegarde
Enter FTP details|Introducir datos FTP|Saisir les paramètres FTP
Enter the FTP connection details before browsing.|Introduce los datos de conexión FTP para explorar.|Saisissez les paramètres FTP pour parcourir les fichiers.
No matching folders or backups.|No se encontraron carpetas ni copias.|Aucun dossier ni sauvegarde ne correspond.
No folders or backups found.|No hay carpetas ni copias.|Aucun dossier ni sauvegarde.
Showing the first 500 entries. You can also enter a path manually.|Se muestran las primeras 500 entradas. También puedes introducir la ruta manualmente.|Les 500 premiers éléments sont affichés. Vous pouvez aussi saisir le chemin manuellement.
copy|copia|copie
copies|copias|copies
Eligible for removal|Se puede eliminar|Suppression possible
eligible for removal|se pueden eliminar|suppression possible
Review removal|Revisar eliminación|Vérifier la suppression
Protected|Protegida|Protégée
Blocked|Bloqueada|Bloquée
Unconfirmed installation outcome|Resultado de instalación sin confirmar|Résultat de l’installation non confirmé
Recovery copy from an unsuccessful installation|Copia de recuperación de una instalación fallida|Copie de récupération après échec de l’installation
Directory changed or could not be verified|El directorio cambió o no se pudo verificar|Dossier modifié ou impossible à vérifier
Size unavailable|Tamaño no disponible|Taille indisponible
Last installation|Última instalación|Dernière installation
Success|Correcta|Réussie
Failure|Error|Échec
Cancelled|Cancelada|Annulée
Timeout|Tiempo agotado|Délai dépassé
Review system checks|Revisar comprobaciones|Consulter les vérifications
Review required system checks|Revisar comprobaciones obligatorias|Vérifier les contrôles requis
Installation log|Registro de instalación|Journal d’installation
Estimated by task count, including skipped steps.|Estimación por tareas, incluidas las omitidas.|Estimation par tâches, y compris les étapes ignorées.
Install|Instalar|Installer
The database passwords disagree. Verify the original password before continuing.|Las contraseñas de la base de datos no coinciden. Verifica la contraseña original.|Les mots de passe de la base diffèrent. Vérifiez le mot de passe d’origine.
Check the database password, secret key and encryption key. A value is missing or too long.|Revisa la contraseña de la base de datos, la clave secreta y la de cifrado. Falta un valor o es demasiado largo.|Vérifiez le mot de passe de la base, la clé secrète et la clé de chiffrement. Une valeur est absente ou trop longue.
Check the original encryption key format.|Verifica el formato de la clave de cifrado original.|Vérifiez le format de la clé de chiffrement d’origine.
Select an .env file smaller than 128 KiB.|Selecciona un archivo .env de menos de 128 KiB.|Sélectionnez un fichier .env de moins de 128 Kio.
An error occurred|Ocurrió un error|Une erreur est survenue
Map unavailable. Select a location from the list.|Mapa no disponible. Selecciona un lugar de la lista.|Carte indisponible. Choisissez un lieu dans la liste.
Boundary preview unavailable. Check the country files.|No se pueden mostrar los límites. Revisa los archivos del país.|Limites indisponibles. Vérifiez les fichiers du pays.
Use surface previous to check for older installations. Cleanup is always manual.|Usa surface previous para consultar instalaciones anteriores. La limpieza siempre es manual.|Utilisez surface previous pour consulter les installations précédentes. Le nettoyage est toujours manuel.
Connection lost. Run surface previous to check what remains.|Conexión perdida. Ejecuta surface previous para ver qué queda.|Connexion perdue. Lancez surface previous pour voir ce qui reste.
A later installation succeeded at this location. This recovery copy is now eligible for manual removal.|Una instalación posterior se completó aquí. Ya puedes eliminar esta copia manualmente.|Une installation ultérieure a réussi ici. Vous pouvez maintenant supprimer cette copie manuellement.
Exit installer|Salir del instalador|Quitter l’installateur
Log theme|Tema del registro|Thème du journal
Sudo password|Contraseña de sudo|Mot de passe sudo
Loading...|Cargando…|Chargement…
Surface Installation in Progress|Instalación de SURFACE en curso|Installation de SURFACE en cours
Session finished. Exit and run|Sesión finalizada. Sal y ejecuta|Session terminée. Quittez et relancez
again to authenticate.|para volver a autenticarte.|pour vous authentifier.
Installation in progress…|Instalación en curso…|Installation en cours…
View Progress|Ver progreso|Voir la progression
System checks|Comprobaciones del sistema|Vérifications du système
Run checks again|Volver a comprobar|Relancer les vérifications
Checking this computer…|Comprobando este equipo…|Vérification de cet ordinateur…
Passed|Correcto|Réussi
Failed|Error|Échec
Review|Revisar|À vérifier
System|Sistema|Système
Processor and memory|Procesador y memoria|Processeur et mémoire
Application|Aplicación|Application
Connectivity|Conectividad|Connexion
Destination|Destino|Destination
Installation|Instalación|Installation
Free disk space|Espacio libre en disco|Espace disque disponible
Docker and Compose|Docker y Compose|Docker et Compose
Will be installed|Se instalará|Installation prévue
Resolve failed checks before installing.|Resuelve los errores antes de instalar.|Corrigez les erreurs avant l’installation.
No blocking issues found. Review any warnings.|Puedes continuar. Revisa los avisos.|Vous pouvez continuer. Vérifiez les avertissements.
Reinstallation requires confirmation on the Summary tab.|Confirma la reinstalación en Resumen.|Confirmez la réinstallation dans le résumé.
Could not complete checks. Run them again.|Vuelve a ejecutar las comprobaciones.|Relancez les vérifications.
Complete all required fields before installing.|Completa los campos obligatorios antes de instalar.|Remplissez les champs obligatoires avant l’installation.
Installation & Startup Configuration|Instalación e inicio|Installation et démarrage
Choose your installation directory and whether to restore a backup. The installation wizard will timeout after 1 hour of inactivity.|Elige el directorio de instalación y decide si deseas restaurar una copia de seguridad. El asistente de instalación se cerrará tras 1 hora de inactividad.|Choisissez votre répertoire d’installation et indiquez si vous souhaitez restaurer une sauvegarde. L’assistant d’installation se fermera automatiquement après une heure d’inactivité.
Path to clone SURFACE repository:|Directorio de instalación de SURFACE|Dossier d’installation de SURFACE
SURFACE Port:|Puerto de SURFACE|Port de SURFACE
Installation type|Tipo de instalación|Type d’installation
New installation|Instalación nueva|Nouvelle installation
Restore a database backup|Restaurar una copia de la base de datos|Restaurer une sauvegarde de la base
Choose a PostgreSQL 13 physical backup (.tar.gz) outside the installation directory. Have the original|Elige una copia física de PostgreSQL 13 (.tar.gz) fuera del directorio de instalación. Prepara el archivo original|Choisissez une sauvegarde physique PostgreSQL 13 (.tar.gz) hors du dossier d’installation. Préparez le fichier d’origine
ready for the Security tab.|para la sección Seguridad.|pour la section Sécurité.
Retrieve via FTP|Obtener por FTP|Récupérer par FTP
Backup dump file path on host machine:|Ruta de la copia en el servidor|Chemin de la sauvegarde sur le serveur
Browse this server|Explorar este servidor|Parcourir ce serveur
Use a trusted network. FTP sends credentials and data without encryption. Paths start in the FTP account’s login directory.|Usa una red de confianza. FTP envía datos y credenciales sin cifrar. Las rutas empiezan en el directorio inicial de FTP.|Utilisez un réseau de confiance. FTP transmet les identifiants et les données sans chiffrement. Les chemins commencent dans le dossier de connexion FTP.
FTP Host|Servidor FTP|Serveur FTP
Port:|Puerto|Port
Username:|Usuario|Identifiant
Password:|Contraseña|Mot de passe
Show Password|Mostrar contraseña|Afficher le mot de passe
Hide Password|Ocultar contraseña|Masquer le mot de passe
Dump Path on FTP:|Ruta de la copia en FTP|Chemin de la sauvegarde FTP
Browse FTP server|Explorar servidor FTP|Parcourir le serveur FTP
Test FTP Connection|Probar conexión FTP|Tester la connexion FTP
Home|Inicio|Accueil
Up one folder|Subir un nivel|Dossier parent
Close|Cerrar|Fermer
Loading folders and backups…|Cargando carpetas y copias…|Chargement des dossiers et sauvegardes…
Could not read this folder. Enter the file path manually.|Introduce la ruta del archivo manualmente.|Saisissez le chemin du fichier manuellement.
Restore access to your existing data|Recupera el acceso a tus datos|Rétablir l’accès aux données
Use the .env from this backup or enter its three original values below. Only those values are submitted. The file itself stays in your browser.|Usa el archivo .env de esta copia o introduce sus tres valores originales. Solo se envían esos valores. El archivo permanece en el navegador.|Utilisez le fichier .env de la sauvegarde ou saisissez les trois valeurs d’origine. Seules ces valeurs sont envoyées. Le fichier reste dans le navigateur.
Create an additional administrator with a new username|Crear otro administrador con un usuario nuevo|Créer un autre administrateur avec un nouvel identifiant
Existing users and passwords are restored with the database.|Se restauran los usuarios y contraseñas con la base de datos.|Les comptes et mots de passe sont restaurés avec la base de données.
Reading settings…|Leyendo configuración…|Lecture des paramètres…
Imported three values. Confirm this file belongs to the selected backup.|Se importaron tres valores. Confirma que el archivo corresponde a esta copia.|Trois valeurs importées. Vérifiez que le fichier correspond à cette sauvegarde.
Administrative User & Security Setup|Administrador y seguridad|Administrateur et sécurité
Set up the administrative account and security configuration. Define the primary admin credentials (username, email, password) and generate a security key to secure system authentication and protect critical operations.|Configura la cuenta del administrador con usuario, correo y contraseña. Genera las claves para proteger la autenticación y las operaciones críticas.|Définissez le nom, le courriel et le mot de passe du compte administrateur. Générez les clés pour protéger l’authentification et les opérations critiques.
Admin Username:|Usuario administrador|Identifiant administrateur
Admin Password:|Contraseña del administrador|Mot de passe administrateur
Confirm Admin Password:|Confirmar contraseña|Confirmer le mot de passe
Admin Email:|Correo del administrador|Courriel administrateur
Passwords match.|Las contraseñas coinciden.|Les mots de passe correspondent.
Passwords do not match.|Las contraseñas no coinciden.|Les mots de passe diffèrent.
Show security values|Mostrar valores de seguridad|Afficher les valeurs de sécurité
Hide security values|Ocultar valores de seguridad|Masquer les valeurs de sécurité
Database password|Contraseña de la base de datos|Mot de passe de la base
Generate|Generar|Générer
SURFACE secret key|Clave secreta de SURFACE|Clé secrète SURFACE
Encryption key|Clave de cifrado|Clé de chiffrement
Country configuration|Configuración del país|Configuration du pays
Choose a marker or use the list. Select a numbered group to zoom in.|Elige un marcador o usa la lista. Selecciona un grupo numerado para acercarte.|Choisissez un repère ou utilisez la liste. Sélectionnez un groupe numéroté pour zoomer.
Search by name or code|Buscar por nombre o código|Rechercher par nom ou code
No matching locations.|No se encontraron ubicaciones.|Aucun lieu trouvé.
Country or territory|País o territorio|Pays ou territoire
Choose a country or territory|Elige un país o territorio|Choisissez un pays ou territoire
Your selection sets the time zone, map centre, spatial boundaries and WIS2 topic.|La selección define la zona horaria, el centro del mapa, los límites y el tema WIS2.|Votre choix définit le fuseau horaire, le centre de la carte, les limites et la rubrique WIS2.
Time zone|Zona horaria|Fuseau horaire
Map centre · Zoom|Centro del mapa · Zoom|Centre de la carte · Zoom
Edit centre & zoom|Editar centro y zoom|Modifier le centre et le zoom
Click to set the centre. Use + or − to set the starting zoom.|Haz clic para fijar el centro. Usa + o − para ajustar el zoom inicial.|Cliquez pour définir le centre. Utilisez + ou − pour régler le zoom initial.
Done editing|Finalizar edición|Terminer
Reset|Restablecer|Réinitialiser
Spatial boundaries and WIS2 settings|Límites geográficos y configuración WIS2|Limites géographiques et paramètres WIS2
Timezone Name:|Zona horaria|Fuseau horaire
Timezone Offset:|Diferencia horaria|Décalage horaire
Spatial Analysis Initial Latitude:|Latitud inicial|Latitude initiale
Spatial Analysis Initial Longitude:|Longitud inicial|Longitude initiale
Spatial Analysis Final Latitude:|Latitud final|Latitude finale
Spatial Analysis Final Longitude:|Longitud final|Longitude finale
Topic Hierarchy:|Jerarquía de temas|Hiérarchie des rubriques
Setup LRGS capabilities|Configuración de LRGS|Configuration LRGS
LRGS (Local Readout Ground Station) is a system that enables the reception of messages from satellite stations, which is crucial for receiving and processing weather data. By configuring LRGS in SURFACE, you can ensure seamless communication with satellite stations.|LRGS permite recibir mensajes de estaciones por satélite para procesar datos meteorológicos en SURFACE.|LRGS permet à SURFACE de recevoir des messages de stations par satellite pour traiter les données météorologiques.
Note:|Nota|Remarque
This option can be modified after installation.|Puedes cambiar esta opción después de instalar.|Vous pourrez modifier cette option après l’installation.
Enter LRGS Credentials|Introducir credenciales LRGS|Saisir les identifiants LRGS
LRGS User:|Usuario LRGS|Identifiant LRGS
LRGS Password:|Contraseña LRGS|Mot de passe LRGS
Configuration Summary|Resumen de configuración|Résumé de la configuration
If satisfied with the SURFACE configuration settings, click the installation button to proceed.|Revisa la configuración y pulsa el botón de instalación para continuar.|Vérifiez les paramètres puis cliquez sur le bouton d’installation pour continuer.
These values make up the production variables for this installation.|Estos valores definen las variables de producción.|Ces valeurs définissent les variables de production.
New installation · Create administrator and load initial data|Instalación nueva · Crear administrador y cargar datos iniciales|Nouvelle installation · Création du compte administrateur et chargement des données initiales
Country ISO3 Code:|Código ISO3 del país|Code ISO3 du pays
Map Latitude:|Latitud del mapa|Latitude de la carte
Map Longitude:|Longitud del mapa|Longitude de la carte
Map Zoom Level:|Nivel de zoom|Niveau de zoom
Replace the existing SURFACE installation?|¿Reemplazar la instalación de SURFACE?|Remplacer l’installation SURFACE existante ?
Services will stop. The old directory will be moved into a private .surface-previous-… folder beside the new installation. Its data will stay on disk. This does not upgrade or merge the old database. Keep a verified external backup and .env before proceeding.|Se detendrán los servicios. El directorio anterior se moverá a una carpeta privada .surface-previous-… junto a la nueva instalación. Los datos permanecerán en disco. La base anterior no se actualizará ni combinará. Conserva una copia externa verificada y .env antes de continuar.|Les services seront arrêtés. L’ancien dossier sera déplacé dans un dossier privé .surface-previous-… à côté de la nouvelle installation. Les données resteront sur disque. La base ne sera ni mise à niveau ni fusionnée. Conservez une sauvegarde externe vérifiée et .env avant de continuer.
I understand and approve this reinstall.|Entiendo y autorizo la reinstalación.|Je comprends et j’autorise la réinstallation.
Type|Escribe|Saisissez
to confirm|para confirmar|pour confirmer
Install SURFACE|Instalar SURFACE|Installer SURFACE
Reinstall SURFACE|Reinstalar SURFACE|Réinstaller SURFACE
Your SURFACE environment variables have been saved.|Se guardaron las variables de entorno de SURFACE.|Les variables d’environnement SURFACE ont été enregistrées.
SURFACE installation in progress|Instalación de SURFACE en curso|Installation de SURFACE en cours
SURFACE installation result|Resultado de la instalación|Résultat de l’installation
Installation successful.|Instalación correcta.|Installation réussie.
Cancel installation|Cancelar instalación|Annuler l’installation
Open SURFACE|Abrir SURFACE|Ouvrir SURFACE
Exit|Salir|Quitter
Connection lost. Retrying…|Conexión perdida. Reintentando…|Connexion perdue. Nouvelle tentative…
Previous installations|Instalaciones anteriores|Installations précédentes
Check that the new installation works before removing any copies. If you skip cleanup, SURFACE keeps them indefinitely. Nothing is removed automatically. Run|Verifica la nueva instalación antes de eliminar copias. Se conservarán indefinidamente si omites la limpieza. No se elimina nada automáticamente. Ejecuta|Vérifiez la nouvelle installation avant de supprimer des copies. Si vous ignorez le nettoyage, elles seront conservées indéfiniment. Rien ne sera supprimé automatiquement. Lancez
later to remove them.|más adelante para eliminarlas.|plus tard pour les supprimer.
Keep all for now|Conservar todas por ahora|Tout conserver pour le moment
Permanently remove this installation?|¿Eliminar esta instalación definitivamente?|Supprimer définitivement cette installation ?
This deletes the database files, credentials and documents in this directory. You cannot undo this.|Se eliminarán los archivos de la base, las credenciales y los documentos de este directorio. Esta acción es irreversible.|Les fichiers de base de données, les identifiants et les documents du dossier seront supprimés. Cette opération est irréversible.
Type REMOVE to confirm|Escribe REMOVE para confirmar|Saisissez REMOVE pour confirmer
Cancel|Cancelar|Annuler
Permanently remove|Eliminar definitivamente|Supprimer définitivement
Remove now|Eliminar ahora|Supprimer maintenant
Copies kept indefinitely. Run surface cleanup when you’re ready to remove them.|Copias conservadas indefinidamente. Ejecuta surface cleanup para eliminarlas.|Copies conservées indéfiniment. Lancez surface cleanup pour les supprimer.
Selected previous installation removed.|Instalación anterior eliminada.|Installation précédente supprimée.
Removing selected files…|Eliminando archivos…|Suppression des fichiers…
`
    .trim()
    .split('\n')
    .filter((line) => line.trim())
    .map((line) => line.split('|'));
  const catalog = new Map(strings.map((row) => [row[0], row]));
  const languages = ['en', 'es', 'fr'];
  const picker = document.getElementById('surface-language');

  const locale = (window.surfaceLocale = Vue.observable({ index: 0 }));
  const regions = JSON.parse(document.getElementById('country-data')?.textContent || '{}');
  if (Intl.DisplayNames) {
    const names = ['es', 'fr'].map((lang) => new Intl.DisplayNames([lang], { type: 'region' }));
    for (const item of Object.values(regions)) {
      if (item.iso2) catalog.set(item.name, [item.name, ...names.map((n) => n.of(item.iso2))]);
    }
  }
  window.surfaceText = (key) => catalog.get(key)?.[locale.index] || key;
  function change() {
    locale.index = Math.max(0, languages.indexOf(picker.value));
    document.documentElement.lang = picker.value = languages[locale.index];
    document.dispatchEvent(new Event('surface-language-change'));
    try {
      localStorage.setItem('surface.language', picker.value);
    } catch {}
  }
  try {
    picker.value = localStorage.getItem('surface.language') || 'en';
  } catch {}
  picker.addEventListener('change', change);
  change();
  // Explicit Material colours keep small labels legible on light chip backgrounds.
  function statusChip(value) {
    const status = String(value).toUpperCase();
    if (['PASS','SUCCESS','READY'].includes(status)) return 'green lighten-4 green--text text--darken-4';
    if (['FAIL','FAILED','FAILURE','TIMEOUT','INTERRUPTED'].includes(status)) return 'red lighten-4 red--text text--darken-4';
    if (['RUNNING','STARTING','STARTED','PENDING','QUEUED'].includes(status)) return 'blue lighten-4 blue--text text--darken-4';
    if (status === 'CANCELLED') return 'grey lighten-4 grey--text text--darken-4';
    return 'amber lighten-4 brown--text text--darken-4';
  }
  window.surfacePage = (options) =>
    new Vue({
      el: '#installer-ui',
      delimiters: ['[[', ']]'],
      vuetify: new Vuetify({ theme: { themes: { light: { primary: '#165785', success: '#318447' } } } }),
      ...options,
      methods: { t: window.surfaceText, statusChip, ...options.methods },
    });
})();
