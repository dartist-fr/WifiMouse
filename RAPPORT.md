# Rapport WiFiMouse 0.4.0 — audit, développements, tests

Date : 2026-12-15. Base auditée : `main` @ `0f8258b` (v0.3.1).
Environnement de développement : Linux, Python 3.12, Node 24, **pas de JDK/Android SDK,
pas de PC Windows, pas de téléphone physique**. Tout ce qui exige Windows ou un
appareil réel est signalé comme non testé ci-dessous — aucun test physique n'est prétendu.

## 1. Audit initial

### Architecture réelle
- `server.py` (702 lignes) : aiohttp + pynput, HTTP/WebSocket port 8765, découverte
  UDP broadcast port 8766, bureau distant `mss`+Pillow en JPEG ~10 fps,
  lanceur d'applications via PowerShell, API fichiers protégée par jeton `X-Token`.
- `index.html` (1 046 lignes) : PWA de contrôle, onglets clavier/média/applis/
  bureau distant/fichiers/web/touches/alimentation, trackpad tactile, clavier
  par diff sur champ caché.
- `android/.../MainActivity.java` (463 lignes) : découverte UDP, liste d'appareils
  connus (nom/IP), WebView cleartext vers le PC. Aucune dépendance externe,
  minSdk 26, targetSdk 34.

### Points forts
- Simplicité assumée : zéro dépendance Android, stdlib + 4 paquets Python.
- Découverte sans IP à saisir, appareils connus mémorisés, retour liste par bouton retour.
- Le téléphone n'envoie qu'un **nom** d'application, jamais une commande (bon réflexe).
- Journal de démarrage avant les imports tiers (échecs silencieux évités sous `pythonw`).
- Bureau distant : image suivante envoyée seulement quand la précédente est partie (pas d'accumulation).

### Faiblesses et bugs constatés
1. **Sécurité (modèle)** : sans PIN, tout appareil du LAN obtient un jeton
   (WebSocket `auth` acceptée d'office) puis peut contrôler souris/clavier,
   fichiers et alimentation. HTTP clair. Assumé et documenté, mais c'est LE risque principal.
2. **`discover_apps()` bloquant et non caché** : PowerShell (jusqu'à 20 s) relancé à
   chaque connexion et chaque ouverture du gestionnaire, dans la boucle d'événements.
3. **Trackpad** : délai d'attente du double-tap de 400 ms avant chaque clic simple
   (latence perçue), aucun réglage tap-to-click/haptique/inversion.
4. **Upload limité à 100 Mo** (`client_max_size`), sans progression ni annulation côté client.
5. **Fichiers** : ni recherche, ni renommer, ni supprimer, ni dates, ni nouveau dossier.
6. **Power** : `restart`/`shutdown`/`sleep` exécutés sans confirmation côté serveur,
   sans liste de validation explicite ni anti-répétition.
7. **Validations faibles** : `click n` non borné, `text` illimité, `bs n` négatif possible,
   raccourcis non bornés, `move` non clampé.
8. **`handle()` synchrone dans la boucle** : saisie longue, lancement d'appli ou
   ouverture d'URL pouvaient bloquer les autres commandes.
9. **Reconnexion fixe à 2 s**, sans backoff ni reprise sur retour du réseau.
10. **Android** : pas d'auto-connexion, pas d'état en ligne/hors ligne fiable,
    pas de MAC (donc pas de Wake-on-LAN), pas de partage natif, pas de pont JS,
    validation IP manuelle quasi absente, WebView non durcie.
11. **Bureau distant** : fps fixe ~10, objet `mss` recréé à chaque image.
12. **Aucun test automatisé**, pas de version serveur exposée (impossible de vérifier
    une mise à jour), pynput obligatoire même pour importer le module.

## 2. Développements réalisés (7 fonctionnalités)

### 2.1 Allumage et extinction du PC
- Serveur : `server_info()` expose version, hostname, MAC (`uuid.getnode`, rejet de la
  MAC aléatoire via bit multicast), `wol_available`, fonctionnalités ; découverte UDP
  et `/api/info` enrichis. Power : liste blanche stricte, `confirm=true` exigé pour
  veille/redémarrage/arrêt, anti-répétition 3 s, résultat renvoyé au client.
- Android : état 🟢/⚪ + version + « réveil dispo » par appareil, bouton **Allumer**
  (magic packet 102 octets, 3 envois, diffusion 255.255.255.255 + /24 déduit +
  diffusion personnalisée, port configurable, dialogue MAC si inconnue), sondage
  30 s puis ouverture automatique, appui long = oublier (MAC incluse).
- Limites documentées dans le README (BIOS, carte réseau, démarrage rapide,
  WoWLAN, veille prolongée). **Non testé sur matériel réel.**

### 2.2 Presse-papiers partagé
- Serveur : `GET/POST /api/clipboard` (jeton requis), Windows via ctypes
  `CF_UNICODETEXT` (alloc/lock/close propres), repli mémoire explicite hors Windows
  (`backend` renvoyé, pas de faux succès), limite 100 000 caractères, anti-doublon SHA-256.
- Client (onglet Outils) : lecture du presse-papiers téléphone via pont natif Android
  ou `navigator.clipboard`, envoi/récupération/copie uniquement sur appui explicite,
  empreinte anti-boucle. Aucune transmission sans consentement.
- Limite : texte/liens uniquement (pas d'images), pas de synchro automatique
  (restrictions Android en arrière-plan) — choix délibéré.

### 2.3 Connexion automatique au dernier PC
- Android : préférence activée par défaut (case visible), connexion au dernier PC
  en ligne ou au seul PC en ligne après découverte, pas d'auto-connexion si un
  partage est en attente ou après retour volontaire à la liste, délai 600 ms
  pour laisser l'utilisateur intervenir. Interface non bloquée (découverte en thread).

### 2.4 Envoyer du contenu Android vers le PC
- Manifest : filtres `SEND`/`SEND_MULTIPLE` (texte, image, vidéo, audio, application),
  `singleTop` + `onNewIntent`. Choix du PC dans la liste (hors ligne refusé avec
  explication), actions adaptées (enregistrer / enregistrer+ouvrir / presse-papiers /
  ouvrir lien), progression + annulation, multipart en streaming
  (`setFixedLengthStreamingMode` si taille connue, sinon chunked), jeton via
  `/api/pair` stocké en préférences, ré-appairage unique sur 401.
- Serveur : `POST /api/share` (texte/lien), upload sans chemin → `Téléchargements/WiFiMouse`,
  `?open=1`, chemins retournés, limite relevée à 2 Gio en streaming.
- Limite : reprise d'un envoi interrompu non implémentée (ré-envoi complet) ;
  les URI partagées ne survivent pas à la mort du processus.

### 2.5 Mise à jour automatique du serveur PC
- `GET /api/update/check`, `POST /api/update/apply`, `POST /api/update/rollback`
  (jeton + confirmation). GitHub Releases `dartist-fr/WifiMouse` via urllib en
  `to_thread`, comparaison semver pure, asset zip préféré sinon zipball,
  SHA-256 vérifié si l'empreinte est fournie, contrôle de syntaxe du nouveau
  `server.py`, sauvegarde horodatée `backup/`, extraction anti-zip-slip avec
  liste blanche, `trusted.json`/`apps.json`/`logs/` jamais écrasés, rollback
  automatique sur erreur, redémarrage différé détaché.
- Interface : version actuelle, vérifier, mettre à jour, version précédente,
  vérification automatique optionnelle.
- Limite : aucune Release n'existe encore sur GitHub — le mécanisme est testé sur
  archives locales, **pas** de bout en bout contre une vraie release.

### 2.6 Mode présentation
- Onglet dédié : grandes zones (suivante/précédente en pleine largeur),
  première/dernière, noir (B) / blanc (W), F5/Échap, pavé laser tactile.
- Serveur : message WS `present`, mapping pur testable, laser = déplacement
  absolu + point rouge tkinter toujours au premier plan (thread dédié, masqué
  après 4 s), repli curseur si tkinter indisponible.
- Limite : B/W n'agissent que pendant un diaporama plein écran ; le point laser
  tkinter n'a pas pu être testé sous Windows ici.

### 2.7 Dictée vocale vers le PC
- Pont JS `WiFiMouseNative.startDictation(lang)` → `RecognizerIntent` natif
  FR/EN (aucune permission micro propre à l'appli), retour par
  `evaluateJavascript` (`onDictationResult`/`onDictationError`), aperçu éditable,
  envoi/annulation. Repli Web Speech API dans un navigateur compatible.
- Limite : qualité/ponctuation = celles du service de reconnaissance du téléphone.

## 3. Améliorations de l'existant

| Domaine | Avant | Après |
|---|---|---|
| Trackpad | clic après 400 ms | 280 ms, tap-to-click/haptique/inversion réglables |
| Clavier/touches | F5/F11 seulement | F1–F12, Page ↑/↓, Insert, Win+E/L/D, Alt+F4, Ctrl+Maj+Échap |
| Média | 4 modes, pas de stop | + mode générique, bouton stop par mode |
| Applis | détection PowerShell à chaque fois | cache 60 s (+ forcer), recherche instantanée, favoris ★ triés en premier |
| Navigateur | favoris seulement | barre d'adresse/recherche, onglets préc./suiv., recherche page |
| Bureau distant | ~10 fps fixe, mss recréé | 8/12/20 fps selon qualité, mss réutilisé par thread |
| Fichiers | liste + envoi 100 Mo | recherche bornée, renommer/supprimer/mkdir, dates, progression + annulation, 2 Gio streaming |
| Connexion | retry fixe 2 s | backoff exponentiel + jitter, événement `online`, toasts de résultat |
| Serveur | validations minimales, bloquant | clamps/allowlist partout, commandes lentes en `to_thread`, pynput optionnel, `make_app()` |
| Android | liste basique | état, WoL, auto-connexion, partage, pont JS, IP validée, WebView durcie |
| Accessibilité | partielle | `aria-labels` sur onglets et nouvelles actions |

Aucune fonctionnalité existante n'a été supprimée ; `apps.json` au format
`{"Nom": "commande"}` reste lu (converti à la volée pour les favoris),
`trusted.json` et les réglages `localStorage` sont préservés.

## 4. Résultats des tests

### Réussis (ici, reproductibles)
- `python -m unittest discover -s tests -v` : **20 tests, OK** (fonctions pures :
  version/MAC/présentation/power/clamps/URL/sélection d'asset ; mise à jour sur
  dossiers temporaires : préservation config, anti-zip-slip, rollback, refus des
  archives invalides ; endpoints via aiohttp test utils : info, pair, presse-papiers
  401 + aller-retour + anti-doublon, partage texte, fichiers ls/recherche/mkdir/
  rename/delete protégé, upload vers dossier de partage, favoris, garde update,
  WebSocket auth + présentation + refus power sans confirmation).
- `py_compile` serveur + tests ; extraction du script de `index.html` +
  `node --check` : OK ; aucun `id` HTML dupliqué.
- Smoke test serveur réel (headless, sans pynput) : `/api/info` 200 avec version/MAC,
  `/` 200, `/api/pair` émet un jeton.
- Java : analyse syntaxique par parseur (javalang) OK, manifest XML valide,
  accolades/parenthèses équilibrées, relecture API 26+.

### Échoués puis corrigés pendant le développement
- Application aiohttp liée à une boucle d'événements (tests) → factorisation `make_app()`.
- `SyntaxError` d'un `server.py` de mise à jour non convertie → refus propre `ValueError`.
- Duplication accidentelle du contenu de `server.py` lors d'un patch (repérée à la relecture du diff avant commit, fichier restauré puis patch réappliqué proprement, tests relancés : 20/20).

### Non réalisables dans cet environnement
- **Compilation APK** : pas de JDK ni d'Android SDK ici. Le code Java est écrit
  pour API 26+/Java 17 sans dépendance, mais **l'APK n'a pas été compilé**.
- **Windows réel** : presse-papiers ctypes, power, laser tkinter, détection
  PowerShell, luminosité, bureau distant `mss` — code relu, non exécuté sous Windows.
- **Téléphone réel** : découverte UDP, WoL matériel, partage depuis d'autres applis,
  dictée, pont JS — non testés physiquement.
- **Mise à jour de bout en bout** : aucune GitHub Release publiée à ce jour.

### Bugs/limites restants connus
- Modèle sans PIN : risque assumé, voir §5 idée n°1.
- Pas de reprise d'upload interrompu ; pas d'images dans le presse-papiers.
- Laser : un seul écran (moniteur principal) ; B/W dépendants du logiciel de présentation.
- Le redémarrage post-mise-à-jour sous Windows repose sur un processus détaché
  différé de 2 s (à valider sur le PC).

## 5. Prochaines évolutions possibles (10 idées classées)

Classement par utilité quotidienne, faisabilité, intérêt, priorité (1 = d'abord).

| # | Idée | Utilité | Faisabilité | Priorité |
|---|---|---|---|---|
| 1 | Appairage avec code/PIN optionnel + révocation par appareil | Très haute (sécurité) | Moyenne | 1 |
| 2 | HTTPS/WSS local avec certificat auto-signé épinglé | Haute | Moyenne | 2 |
| 3 | Reprise d'upload interrompu (chunks + offset) | Haute (gros fichiers) | Moyenne | 3 |
| 4 | Presse-papiers images (capture téléphone → PC et inverse) | Haute | Moyenne | 4 |
| 5 | Widgets/raccourcis Android (tuile QS « verrouiller », raccourcis d'applis) | Haute | Facile | 5 |
| 6 | Mode pavé numérique / télécommande TV (flèches + OK + retour) | Moyenne | Facile | 6 |
| 7 | Multi-écrans bureau distant (choix du moniteur, laser par écran) | Moyenne | Moyenne | 7 |
| 8 | Historique du presse-papiers partagé (10 derniers, épinglés) | Moyenne | Facile | 8 |
| 9 | Réveil programmé (allumer le PC à heure fixe depuis le téléphone) | Moyenne | Facile (AlarmManager + WoL) | 9 |
| 10 | Statistiques de session (latence trackpad, fps bureau distant) dans Outils | Basse | Facile | 10 |

## 6. Ce qu'il reste à faire côté utilisateur
1. Compiler/installer l'APK 0.4.0 (JDK 17 + SDK 34, `gradle -p android assembleDebug`
   ou `android/build-apk.sh`) et tester sur le téléphone.
2. Mettre à jour le serveur sur le PC (copier les fichiers ou `git pull`), relancer,
   vérifier trackpad/clavier/fichiers/présentation/dictée/presse-papiers en conditions réelles.
3. Activer le Wake-on-LAN (BIOS + carte réseau + démarrage rapide désactivé, voir README)
   puis tester « Allumer » PC éteint et en veille.
4. Publier une première GitHub Release `v0.4.0` (ou ultérieure) pour activer la
   mise à jour automatique des prochaines versions.
