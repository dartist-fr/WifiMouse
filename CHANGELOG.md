# Changelog

## 0.4.0 — Télécommande universelle

### Nouvelles fonctionnalités
- **Allumage / extinction** : Wake-on-LAN depuis la liste Android (MAC apprise automatiquement, diffusion + port configurables, sondage 30 s, ouverture auto), état en ligne/hors ligne par appareil, appui long pour oublier. Verrouiller / veille / redémarrer / éteindre avec confirmation côté client **et** serveur.
- **Presse-papiers partagé** bidirectionnel, uniquement sur appui explicite, anti-doublon par empreinte SHA-256 (onglet Outils).
- **Connexion automatique** au dernier PC (ou au seul PC en ligne), désactivable, retour liste sans reconnexion forcée.
- **Partage Android natif** (`SEND` / `SEND_MULTIPLE`) : photos, vidéos, documents, fichiers, liens, texte ; choix du PC, progression, annulation, enregistrer/ouvrir sur le PC (`Téléchargements/WiFiMouse`).
- **Mise à jour du serveur** via GitHub Releases : vérification, SHA-256 si fourni, sauvegarde horodatée, rollback automatique et manuel, configuration jamais écrasée, redémarrage automatique.
- **Mode présentation** : grandes zones tactiles, première/dernière, écrans noir/blanc, F5/Échap, pointeur laser au doigt (point rouge au premier plan, repli curseur).
- **Dictée vocale** FR/EN native Android (ou Web Speech API), aperçu corrigeable avant envoi dans le champ actif du PC.

### Améliorations
- Trackpad : délai de double-tap 400 → 280 ms, toucher-pour-cliquer, vibration et inversion du défilement réglables.
- Clavier/touches : F1–F12, Page ↑/↓, Insert, Win+E/L/D, Alt+F4, Ctrl+Maj+Échap.
- Média : mode générique, bouton stop.
- Applications : recherche instantanée, favoris ★, détection PowerShell mise en cache 60 s.
- Navigateur : barre d'adresse/recherche, onglets précédent/suivant, recherche dans la page.
- Bureau à distance : fps par niveau de qualité (8/12/20), capture `mss` réutilisée par thread.
- Fichiers : recherche récursive bornée, renommer/supprimer/nouveau dossier, dates, envoi avec progression + annulation, limite d'upload 100 Mo → 2 Gio en streaming.
- Connexion : reconnexion WebSocket en backoff exponentiel + jitter, reprise sur événement `online`, messages de résultat du serveur.
- Serveur : `/api/info` et découverte enrichis (version, MAC, hostname, fonctionnalités), validations/clamps systématiques, commandes lentes hors boucle d'événements, pynput optionnel (démarrage headless/test), `make_app()` factorisée.

### Sécurité
- Modèle sans PIN inchangé et documenté comme tel (réseau local de confiance uniquement).
- Power : liste blanche, `confirm=true` exigé pour veille/redémarrage/arrêt, anti-répétition.
- URLs limitées à http/https, raccourcis clavier bornés et validés, noms de fichiers assainis, chemins système protégés, extraction de mise à jour anti-zip-slip avec liste blanche de fichiers.
- WebView Android durcie (accès fichiers/contenu désactivés, contenu mixte interdit).

### Tests
- `tests/test_server.py` : 20 tests (fonctions pures, mise à jour sur dossiers temporaires, endpoints HTTP/WebSocket via aiohttp test utils).

## 0.3.1
- Correction de la liste d'appareils vide, appareils connus mémorisés.

## 0.3.0
- Liste de découverte des appareils, sans PIN, code source de l'appli Android.
