# WiFi Mouse

Pilote ton PC Windows depuis ton téléphone via le même réseau Wi-Fi : trackpad, clics, clavier, commandes multimédia, lanceur d'applications, bureau à distance, transfert de fichiers, mode présentation, dictée vocale, presse-papiers partagé, partage Android natif et réveil du PC (Wake-on-LAN). Version 0.4.0 — voir `CHANGELOG.md` et `RAPPORT.md`.

## Installation

1. Installe Python 3.10 ou plus récent sur le PC.
2. Télécharge ou clone ce dépôt sur le PC.
3. Lance une première fois `server/start.bat` : il installe les dépendances et démarre le serveur dans une fenêtre.
4. Pour le démarrage discret, crée un raccourci vers `server/start_hidden.vbs` dans le dossier Démarrage de Windows (Win + R, puis `shell:startup`). Le serveur se lancera ensuite sans fenêtre à chaque ouverture de session.
5. Sur le téléphone connecté au même Wi-Fi, ouvre l'appli WiFiMouse (dossier `android/`) : elle cherche les PC du réseau qui font tourner le serveur et les affiche dans **Appareils disponibles**. Touche ton PC pour le contrôler. Aucune adresse IP à saisir, aucun PIN : si l'adresse du PC change, l'appli le retrouve toute seule à la prochaine ouverture. Le bouton retour du téléphone ramène à la liste des appareils.

Chaque téléphone connecté reçoit un jeton mémorisé localement dans `server/trusted.json` (utilisé par les API fichiers). Ce fichier contient des jetons privés : ne le partage pas et ne l'ajoute jamais au dépôt.

## Démarrage en arrière-plan

Le raccourci du dossier Démarrage doit pointer vers `server/start_hidden.vbs`, et non vers `server/start.bat`. Pour le remplacer : ouvre `shell:startup`, supprime uniquement l'ancien raccourci WiFiMouse, puis crée un raccourci vers le fichier `server/start_hidden.vbs` du dossier du projet. Pour arrêter le serveur, utilise le Gestionnaire des tâches et termine le processus Python correspondant. Les journaux sont écrits dans `server/logs/server.log` ; ce dossier est ignoré par Git.

Pour lancer WiFiMouse manuellement avec une fenêtre de diagnostic, utilise toujours `server/start.bat`. Le lanceur discret vérifie les dépendances Python avant de démarrer et ne les installe que si un module requis manque ; tout échec de démarrage, y compris un module manquant, est consigné dans `server/logs/server.log`.

## Utilisation

- Zone centrale : déplacer le curseur.
- Un doigt : déplacer le curseur ; deux doigts : faire défiler.
- Bouton central : maintenir puis glisser vers le haut ou le bas pour faire défiler ; un appui simple envoie un clic milieu.
- Menu > Réglages : vitesse du curseur, vitesse de défilement, toucher-pour-cliquer, vibration au clic, inversion du défilement et luminosité de l'écran (si le PC et son écran la prennent en charge).
- **Connexion automatique** : si le dernier PC utilisé (ou le seul PC en ligne) répond, l'appli Android s'y connecte toute seule. Case à cocher sur l'écran des appareils pour désactiver ; le bouton retour ramène toujours à la liste sans reconnecter.
- Bureau à distance : nécessite `mss` et `Pillow`.

## Lanceur d'applications

Dans l'onglet **Applications** de WiFiMouse, ouvre **Gérer les applis** puis **Détecter**. Le serveur recherche les raccourcis du menu Démarrer Windows et du bureau, y compris les raccourcis créés par Chrome pour ses applications web installées (PWA). Tu peux ajouter les applications souhaitées, les retirer ou les renommer. La liste est enregistrée dans `server/apps.json`.

Pour détecter une application Chrome, elle doit être installée dans Chrome et disposer d'un raccourci Windows. Si elle n'apparaît pas, ouvre Chrome, vérifie qu'elle est bien installée comme application, puis relance la détection.

## Appli Android

Le code source de l'appli téléphone est dans `android/` (Java, sans dépendance externe). Pour la compiler : JDK 17 + Android SDK 34, puis `gradle -p android assembleDebug` ; l'APK sort dans `android/app/build/outputs/apk/debug/`. À l'ouverture, l'appli envoie une recherche en broadcast UDP sur le port 8766, chaque serveur WiFiMouse répond avec son nom, et la liste **Appareils disponibles** permet de choisir le PC à contrôler.

## Installer WiFiMouse sans barre d'adresse

Installe WiFiMouse comme **application** depuis le menu d'installation de Chrome, et non comme un simple favori ou raccourci d'onglet. Après l'installation, ferme l'onglet Chrome et ouvre WiFiMouse depuis son icône d'application (écran d'accueil Android ou menu des applications Windows). Le manifeste demande l'affichage autonome, sans barre d'adresse. Si tu ouvres l'adresse directement dans un onglet Chrome, la barre du navigateur reste normale et une page web ne peut pas la masquer elle-même.

## Allumer / éteindre le PC

- **Allumer** (liste des appareils Android) : envoie un paquet Wake-on-LAN (magic packet UDP port 9, diffusion générale + diffusion du sous-réseau) à l'adresse MAC du PC, apprise automatiquement quand le serveur est en ligne (ou saisissable manuellement avec diffusion et port, appui sur « Allumer » si inconnue). L'appli sonde ensuite le PC pendant 30 s et ouvre le contrôle dès qu'il répond. L'état (en ligne / hors ligne, version, réveil dispo) est affiché par appareil ; appui long = oublier l'appareil.
- **Verrouiller, veille, redémarrer, éteindre** : onglet alimentation. Veille/redémarrage/arrêt demandent confirmation côté téléphone **et** côté serveur (`confirm=true`, liste blanche stricte, anti-répétition). Redémarrage/arrêt ont un délai de 10 s annulable.

### Prérequis Wake-on-LAN (à faire une fois sur le PC)

1. **BIOS/UEFI** : activer « Wake on LAN » / « Power On By PCI-E » (nom variable selon la carte mère).
2. **Windows** : Gestionnaire de périphériques → carte réseau → Gestion de l'alimentation → cocher « Autoriser ce périphérique à sortir l'ordinateur du mode veille » et « Autoriser uniquement un paquet magique… » ; onglet Avancé → « Wake on Magic Packet » activé.
3. **Démarrage rapide** : le désactiver (Options d'alimentation) : avec lui, l'arrêt complet est une veille hybride qui bloque souvent le réveil.
4. **Réseau** : le réveil classique exige en général un câble Ethernet. Le Wake-on-Wireless-LAN (Wi-Fi) n'est supporté que par certaines cartes et rarement depuis l'arrêt complet. Depuis la veille prolongée (hibernation), le réveil dépend du matériel et n'est pas garanti. Le téléphone et le PC doivent être sur le même réseau local.

## Presse-papiers partagé

Onglet **Outils** : rien n'est transmis sans appui explicite (pas de synchronisation en arrière-plan, conformément aux restrictions Android).

- « Presse-papiers du téléphone » lit le presse-papiers Android (via l'appli native), puis « Envoyer au PC » le met dans le presse-papiers Windows (Ctrl+V pour coller).
- « Récupérer depuis le PC » affiche le texte du PC, « Copier sur le téléphone » le copie côté Android.
- Une empreinte SHA-256 évite les doublons et les boucles de copie. Limite : 100 000 caractères, texte/liens uniquement.

## Envoyer du contenu depuis Android (partage natif)

Dans n'importe quelle application : **Partager → WiFiMouse** (photos, vidéos, documents, fichiers, liens, texte, envois multiples). Choisis ensuite le PC de destination, puis l'action : enregistrer dans `Téléchargements/WiFiMouse`, enregistrer et ouvrir sur le PC, ou pour un texte/lien : presse-papiers, ouverture ou enregistrement. Progression et annulation sont affichées ; les gros fichiers sont envoyés en streaming.

## Mode présentation

Onglet **Présentation** : grandes zones tactile pour diapositive suivante/précédente, première/dernière, écran noir (touche B) / blanc (W) pendant le diaporama, démarrage (F5) / arrêt (Échap), et pavé **pointeur laser** : le doigt déplace un point rouge toujours au premier plan sur l'écran du PC (avec repli sur le curseur si l'affichage du point est impossible). Compatible PowerPoint, Google Slides et lecteurs PDF plein écran.

## Dictée vocale

Onglet **Outils** → « Dicter » : reconnaissance vocale native Android (français ou anglais, ponctuation selon le service du téléphone), texte affiché et corrigeable avant envoi, puis insertion dans le champ actif du PC. Aucune permission micro propre à WiFiMouse : c'est le service de reconnaissance du système qui écoute. Dans un navigateur, la Web Speech API est utilisée si elle existe.

## Mise à jour du serveur PC

Onglet **Outils** → section mise à jour : version actuelle, « Vérifier » (GitHub Releases de `dartist-fr/WifiMouse`), « Mettre à jour » avec confirmation, « Version précédente » pour revenir en arrière. Vérification automatique optionnelle à la connexion.

**Mise à jour automatique à chaque commit** : au démarrage puis toutes les heures, le serveur compare le dernier commit de la branche `main` sur GitHub au commit installé (noté dans `server/.installed-commit`). Si le repo a changé, il télécharge l'archive du nouveau commit, l'applique avec sauvegarde et protections ci-dessous, puis redémarre tout seul. Au tout premier lancement, il note simplement le commit actuel sans rien appliquer. Pour désactiver : variable d'environnement `WIFIMOUSE_AUTO_UPDATE=0`.

- Téléchargement de l'archive de la release, vérification SHA-256 quand GitHub fournit l'empreinte, contrôle de syntaxe du nouveau `server/server.py` avant installation.
- Sauvegarde horodatée dans `backup/` avant remplacement, restauration automatique si l'installation échoue.
- `server/trusted.json`, `server/apps.json`, `server/logs/` et les configurations personnelles ne sont **jamais** écrasés. Seuls les fichiers du programme (liste blanche) sont remplacés.
- Le serveur redémarre tout seul après la mise à jour ou le retour arrière.

**Publier une release** (mainteneur) : créer une GitHub Release avec un tag `vX.Y.Z` (ex. `v0.5.0`) ; joindre si possible un zip `WiFiMouse-server.zip` contenant `server/server.py`, `web/index.html` et les fichiers du programme à la racine (sinon le zipball du tag est utilisé). Mettre à jour `VERSION` dans `server/server.py` avant de taguer.

## Fichiers, applications, navigateur

- Fichiers : recherche récursive bornée dans le dossier courant, renommer, supprimer (avec confirmation, chemins système protégés), nouveau dossier, tailles et dates, envoi multiple avec progression et annulation, gros fichiers en streaming.
- Applications : recherche instantanée, favoris (★, affichés en premier), détection Windows mise en cache 60 s côté serveur.
- Navigateur : barre d'adresse/recherche, onglet précédent/suivant, recherche dans la page.
- Média : mode générique (flèches/espace) en plus de Système/YouTube/Netflix/VLC, bouton stop.

## Tests

```text
python -m unittest discover -s tests -v
```

Les tests tournent sans écran ni pynput (contrôleurs factices) et n'appliquent jamais de vraie mise à jour.

## Sécurité

WiFi Mouse est conçu pour un réseau local de confiance, **sans PIN** : tout appareil connecté au même Wi-Fi qui choisit ce PC dans l'appli peut le contrôler, y compris ses fichiers. N'utilise donc WiFiMouse que sur ton Wi-Fi personnel protégé, n'expose jamais les ports 8765 (TCP) et 8766 (UDP, découverte) sur Internet, et arrête le serveur si des inconnus partagent ton réseau.

Le trafic local HTTP/WebSocket n'est pas chiffré : évite les réseaux publics ou partagés.

Concrètement, le modèle sans PIN signifie qu'un appareil du réseau local peut obtenir un jeton (connexion WebSocket ou `POST /api/pair`), lire/écrire le presse-papiers du PC, parcourir et modifier ses fichiers, lancer des applications du lanceur et demander veille/redémarrage/arrêt (avec confirmation côté client et serveur, mais sans authentification forte). C'est un choix assumé pour un Wi-Fi personnel de confiance ; si ce modèle ne convient pas, il faudra ajouter un appairage avec code/PIN — voir les pistes dans `RAPPORT.md`. Les commandes système sont limitées à une liste blanche fixe, les URLs ouvertes sont limitées à http/https, les noms de fichiers sont assainis et les chemins système (racines, dossier personnel, fichiers du serveur) sont protégés contre renommage/suppression.

## Dépendances

Elles sont listées dans `server/requirements.txt` et installées par `server/start.bat`.
