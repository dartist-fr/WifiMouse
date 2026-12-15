# WiFi Mouse

Pilote ton PC Windows depuis ton téléphone via le même réseau Wi-Fi : trackpad, clics, clavier, commandes multimédia, lanceur d'applications, bureau à distance et transfert de fichiers.

## Installation

1. Installe Python 3.10 ou plus récent sur le PC.
2. Télécharge ou clone ce dépôt sur le PC.
3. Lance une première fois `start.bat` : il installe les dépendances et démarre le serveur dans une fenêtre.
4. Pour le démarrage discret, crée un raccourci vers `start_hidden.vbs` dans le dossier Démarrage de Windows (Win + R, puis `shell:startup`). Le serveur se lancera ensuite sans fenêtre à chaque ouverture de session.
5. Sur le téléphone connecté au même Wi-Fi, ouvre l'appli WiFiMouse (dossier `android/`) : elle cherche les PC du réseau qui font tourner le serveur et les affiche dans **Appareils disponibles**. Touche ton PC pour le contrôler. Aucune adresse IP à saisir, aucun PIN : si l'adresse du PC change, l'appli le retrouve toute seule à la prochaine ouverture. Le bouton retour du téléphone ramène à la liste des appareils.

Chaque téléphone connecté reçoit un jeton mémorisé localement dans `trusted.json` (utilisé par les API fichiers). Ce fichier contient des jetons privés : ne le partage pas et ne l'ajoute jamais au dépôt.

## Démarrage en arrière-plan

Le raccourci du dossier Démarrage doit pointer vers `start_hidden.vbs`, et non vers `start.bat`. Pour le remplacer : ouvre `shell:startup`, supprime uniquement l'ancien raccourci WiFiMouse, puis crée un raccourci vers le fichier `start_hidden.vbs` du dossier du projet. Pour arrêter le serveur, utilise le Gestionnaire des tâches et termine le processus Python correspondant. Les journaux sont écrits dans `logs/server.log` ; ce dossier est ignoré par Git.

Pour lancer WiFiMouse manuellement avec une fenêtre de diagnostic, utilise toujours `start.bat`. Le lanceur discret vérifie les dépendances Python avant de démarrer et ne les installe que si un module requis manque ; tout échec de démarrage, y compris un module manquant, est consigné dans `logs/server.log`.

## Utilisation

- Zone centrale : déplacer le curseur.
- Un doigt : déplacer le curseur ; deux doigts : faire défiler.
- Bouton central : maintenir puis glisser vers le haut ou le bas pour faire défiler ; un appui simple envoie un clic milieu.
- Menu > Réglages : vitesse du curseur, vitesse de défilement et luminosité de l'écran (si le PC et son écran la prennent en charge).
- Bureau à distance : nécessite `mss` et `Pillow`.

## Lanceur d'applications

Dans l'onglet **Applications** de WiFiMouse, ouvre **Gérer les applis** puis **Détecter**. Le serveur recherche les raccourcis du menu Démarrer Windows et du bureau, y compris les raccourcis créés par Chrome pour ses applications web installées (PWA). Tu peux ajouter les applications souhaitées, les retirer ou les renommer. La liste est enregistrée dans `apps.json`.

Pour détecter une application Chrome, elle doit être installée dans Chrome et disposer d'un raccourci Windows. Si elle n'apparaît pas, ouvre Chrome, vérifie qu'elle est bien installée comme application, puis relance la détection.

## Appli Android

Le code source de l'appli téléphone est dans `android/` (Java, sans dépendance externe). Pour la compiler : JDK 17 + Android SDK 34, puis `gradle -p android assembleDebug` ; l'APK sort dans `android/app/build/outputs/apk/debug/`. À l'ouverture, l'appli envoie une recherche en broadcast UDP sur le port 8766, chaque serveur WiFiMouse répond avec son nom, et la liste **Appareils disponibles** permet de choisir le PC à contrôler.

## Installer WiFiMouse sans barre d'adresse

Installe WiFiMouse comme **application** depuis le menu d'installation de Chrome, et non comme un simple favori ou raccourci d'onglet. Après l'installation, ferme l'onglet Chrome et ouvre WiFiMouse depuis son icône d'application (écran d'accueil Android ou menu des applications Windows). Le manifeste demande l'affichage autonome, sans barre d'adresse. Si tu ouvres l'adresse directement dans un onglet Chrome, la barre du navigateur reste normale et une page web ne peut pas la masquer elle-même.

## Sécurité

WiFi Mouse est conçu pour un réseau local de confiance, **sans PIN** : tout appareil connecté au même Wi-Fi qui choisit ce PC dans l'appli peut le contrôler, y compris ses fichiers. N'utilise donc WiFiMouse que sur ton Wi-Fi personnel protégé, n'expose jamais les ports 8765 (TCP) et 8766 (UDP, découverte) sur Internet, et arrête le serveur si des inconnus partagent ton réseau.

Le trafic local HTTP/WebSocket n'est pas chiffré : évite les réseaux publics ou partagés.

## Dépendances

Elles sont listées dans `requirements.txt` et installées par `start.bat`.
