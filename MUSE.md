# MUSE.md — WiFiMouse

Instructions pour Muse (et tout assistant IA) travaillant sur ce repo.
Propriétaire : Damien (dartist-fr). Répondre en français, messages courts et directs.

## Le projet

WiFiMouse recrée l'application WiFi Mouse en version maison et gratuite :
le téléphone contrôle le PC Windows sur le réseau local.

- **Serveur PC** : `server/server.py` (Python, aiohttp + pynput + mss + Pillow),
  port **8765** (HTTP + WebSocket), découverte **UDP 8766**.
- **Page de contrôle** : `web/index.html` (une seule page, servie par le serveur),
  PWA avec `web/manifest.webmanifest`, `web/sw.js`, icônes `web/icon-192.png`,
  `web/icon-512.png`, `web/icon-maskable.png`.
- **Appli Android** : `android/`, Java pur sans dépendance,
  `fr.dartist.wifimouse`, minSdk 26, targetSdk 34.
  À l'ouverture : liste « Appareils disponibles » (découverte broadcast UDP
  `WIFIMOUSE_DISCOVER_V1`), appareils connus gardés en mémoire
  (`known_devices`), choix du PC, contrôle en WebView plein écran,
  bouton retour = retour à la liste, adresse manuelle en secours.

Fonctions : trackpad (clics, défilement, glisser), clavier, télécommande
média, raccourcis personnalisables, lanceur d'applis (`server/apps.json`),
contrôles navigateur et favoris, bureau à distance, gestionnaire de
fichiers (navigation, téléchargement, envoi, ouverture sur le PC).

## Choix de conception à respecter

- **Aucun PIN, aucune IP à saisir** : décision explicite de Damien.
  L'appli découvre les PC et il choisit. Ne pas réintroduire de PIN
  sans sa demande. Conséquence assumée et à rappeler dans la doc :
  tout appareil connecté au même WiFi peut contrôler le PC, fichiers
  compris. WiFi personnel protégé uniquement, ne jamais exposer les
  ports 8765/8766 sur Internet.
- Un jeton est émis automatiquement à la connexion WebSocket et stocké
  dans `server/trusted.json` (à côté de `server/server.py`) pour les API fichiers
  (en-tête `X-Token`). Supprimer `server/trusted.json` révoque les jetons.
- Interface téléphone : même esprit que l'app de référence, logo
  souris + ondes WiFi sur fond bleu (ne pas changer le logo sans demande).
- Avant une correction, vérifier que chaque changement est nécessaire
  et prouvé ; pas de refactoring spéculatif, pas de modifications empilées
  sans justification. Dire clairement ce qui est testé et ce qui ne l'est pas.

## Lancer et tester

PC Windows (dossier d'installation de Damien : `C:\WifiMouse-Git`) :

- `server/start.bat` : installe les dépendances (`py -m pip`, `pip` seul n'est
  pas dans le PATH chez Damien) et lance le serveur avec console.
- `server/start_hidden.vbs` : démarrage silencieux (autostart), vérifie les
  imports du Python lancé et n'installe `server/requirements.txt` que si un
  module manque.
- Copier les fichiers ne lance pas le serveur : il faut démarrer
  `server/start.bat`/`server/start_hidden.vbs`, et tuer l'ancien processus Python
  avant de relancer une nouvelle version (sinon l'ancienne instance
  garde le port 8765, erreur 10048 ; le serveur affiche alors un
  message clair de double lancement).
- Journal : `server/logs/server.log`, mis en place avant les imports tiers
  pour qu'un échec silencieux laisse une trace. Ne jamais demander à
  Damien de coller `server/trusted.json`, `server/logs/server.log` en entier, un
  jeton ou une clé dans le chat.

Android :

- `android/build-apk.sh` compile sans Gradle (aapt2, javac, d8,
  zipalign, apksigner) ; variables `JAVA_HOME`, `ANDROID_SDK`,
  `DEBUG_KEYSTORE`. Les fichiers Gradle existent pour un environnement
  normal mais n'ont pas été validés partout.
- L'icône Android est copiée depuis `web/icon-512.png` à la racine au
  moment de compiler (les PNG dans `mipmap-xxxhdpi` sont ignorés par git).

## Versions et releases (Obtainium)

- Mises à jour de l'appli via **Obtainium** sur ce repo GitHub :
  chaque release contient l'APK en pièce jointe.
- Nom d'asset stable : `WiFiMouse-vX.Y.Z.apk`, plus
  `WiFiMouse-server-vX.Y.Z.zip` quand le serveur change.
- À chaque version : augmenter `versionCode` et `versionName` dans
  `android/app/build.gradle` **et** dans `android/build-apk.sh`
  (le manifeste est injecté par le script).
- **Même clé de signature à chaque APK**, sinon Android refuse la mise
  à jour par-dessus. La clé debug de Damien est conservée hors repo :
  ne jamais la committer, ni `local.properties`, ni les APK, ni les
  sorties de build, ni `server/trusted.json`, ni `server/logs/`.
- Publier sur `main`, vérifier le HEAD distant avant de pousser,
  relire le commit sur GitHub après publication, puis créer la release
  (tag `vX.Y.Z`, notes en français : nouveautés, installation, sécurité).

## État connu

- Version courante : **v0.3.1** (découverte sans PIN, appareils en mémoire).
- La découverte UDP fonctionne sur le réseau de Damien ; tout nouveau
  comportement réseau ou Windows réel doit être validé chez lui et
  annoncé comme non testé tant qu'il ne l'a pas confirmé.
