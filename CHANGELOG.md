# Changelog

Toutes les modifications notables de ce projet seront documentées dans ce fichier.

Le format est basé sur [Keep a Changelog](https://keepachangelog.com/fr/1.0.0/),
et ce projet adhère au [Semantic Versioning](https://semver.org/lang/fr/).

---

## [1.8.0] - 2026-12-02

### ✨ Nouveau : planning de charge via le compte Mobilize (optionnel)

L'API locale de la borne n'expose pas le planning de charge : il est enregistré dans le cloud Mobilize de l'appli My PowerBox. Cette version permet, en option, de le lire et de le modifier depuis Home Assistant.

- Étape optionnelle **Compte Mobilize** à la création de l'intégration et dans les options : ajout, reconnexion, retrait
- Connexion par **e-mail et mot de passe Renault ID**, directement dans Home Assistant ; le mot de passe n'est pas enregistré
- Connexion par navigateur en option avancée, pour les comptes qui exigent une vérification supplémentaire
- Session conservée et renouvelée automatiquement ; si elle expire, Home Assistant lance la **réauthentification**
- Identifiants publics de l'appli My PowerBox fournis par l'intégration : rien à saisir
- **PowerBox Planning de charge** (`sensor.powerbox_charge_schedule`) : plages en heure locale ; attributs `slots`, `slots_utc`, `smart_charge`, `soc_min_level`, `eco_mode_dates` ; lecture toutes les heures
- Service **`mobilize_powerbox.set_charge_schedule`** : plages en heure locale (Europe/Paris) converties en UTC avec le décalage du jour, ce qui corrige le décalage d'une heure que l'appli laisse au changement d'heure ; écriture seulement si le planning diffère, puis relecture de vérification ; refus des plages mal formées ou qui se chevauchent

### ⚡ Amélioré
- Le menu **Configurer** propose désormais « Identifiants de la borne », « Compte Mobilize » et, si un compte est configuré, « Retirer le compte Mobilize »
- Suppression de la constante obsolète `CONN_CLASS_LOCAL_POLL` (avertissement au démarrage, retirée de Home Assistant en 2027.5)
- Diagnostics : jetons, clés et identifiant de borne du compte Mobilize masqués
- Tests automatisés : conversion UTC et heure d'été, client cloud, parcours de configuration

### 🔧 Corrigé
- Après une modification dans **Configurer** (identifiants ou compte Mobilize), l'intégration ne se rechargeait pas sur les versions récentes de Home Assistant : toutes les entités restaient indisponibles jusqu'au redémarrage

### 📚 Documentation
- README : section « Planning de Charge » (connexion, capteur, service, exemple d'automatisation) et dépannage
- README lisible dans HACS : les encadrés GitHub (`> [!NOTE]`), mal affichés par HACS, sont remplacés par du Markdown simple

### ⚠️ Compatibilité
- Une entrée sans compte Mobilize fonctionne comme avant, en local uniquement
- La partie cloud repose sur l'API non officielle de l'appli My PowerBox : une mise à jour de l'appli peut la casser, sans effet sur les entités locales

---

## [1.7.0] - 2026-11-02

### 🔧 Corrigé
- Quand l'API locale de la borne ne répond plus, les capteurs affichaient indéfiniment les dernières valeurs connues (jusqu'à 12 jours observés), ce qui faussait les automatisations et masquait la panne. Ils passent maintenant **indisponibles** après 5 minutes sans réponse (30 minutes pour la configuration)
- Une erreur de connexion ne force plus une nouvelle authentification (qui déconnectait l'interface web) : le jeton est conservé et renouvelé seulement sur un 401

### ⚡ Amélioré
- **Une seule connexion HTTPS** partagée par tous les endpoints au lieu d'une nouvelle connexion TLS par requête (`Connection: close`), requêtes sérialisées entre coordinateurs. La borne ferme les connexions inactives après ~30 s : une nouvelle tentative automatique couvre ce cas
- État de la borne interrogé toutes les 60 s (au lieu de 30 s)

### ✨ Nouvelles Entités (diagnostic)
- **PowerBox Mémoire Disponible** (Mio) et **PowerBox Charge CPU** (%), depuis `/status/sys_state`, pour suivre l'état de la borne avant un blocage

---

## [1.6.0] - 2026-11-02

### ✨ Nouvelle Entité
- **PowerBox Puissance Active Foyer** (W), utilisable comme capteur de puissance réseau dans le tableau de bord Énergie ([#2](https://github.com/MisterMonk3y/ha-mobilize-powerbox/issues/2))
  - Mode `SiteConsumption` : valeur exacte, calculée par phase avec P = √(S² − Q²)
  - Mode `TiC` : la borne ne remonte pas la puissance réactive, la valeur reprend la puissance apparente (attribut `estimated: true`)

### 🔧 Corrigé
- Le bouton **Configurer** plantait (`PowerBoxOptionsFlow() takes no arguments`)
- Les options enregistrées n'étaient jamais appliquées : elles permettent maintenant de changer le compte et le mot de passe (testés avant l'enregistrement) et l'option SSL

### ⚠️ Compatibilité
- Home Assistant 2024.11 minimum

---

## [1.5.1] - 2026-10-28

### 🔧 Corrigé
- Courant TiC et Puissance TiC restaient « Inconnu » en mode de gestion dynamique `SiteConsumption` (pince ampèremétrique) : l'intégration lit maintenant `SiteConsumptionMeter` quand le compteur `TiC` est absent, et additionne les puissances par phase quand le total vaut 0 ([#2](https://github.com/MisterMonk3y/ha-mobilize-powerbox/issues/2))
- Courant, Tension et Puissance restaient figés hors charge : quand les valeurs du compteur de session sont périmées, l'intégration utilise le Power Board Meter, toujours à jour ([#2](https://github.com/MisterMonk3y/ha-mobilize-powerbox/issues/2))

### ✨ Amélioré
- Attribut `source` sur Courant TiC / Puissance TiC indiquant le compteur utilisé (`TiC` ou `SiteConsumptionMeter`)

---

## [1.5.0] - 2026-10-28

### ✨ Nouvelles Entités — État de la borne et du branchement

Nouveau coordinateur (30 s) sur `/status/chargingmodule` et `/status/custominfo`.

#### Capteurs binaires
- Câble branché
- Véhicule connecté (pilote IEC 61851 en B/C)
- En charge
- Prise verrouillée

#### Capteurs
- État de charge (Charging, NoCharging, SuspendedEV, SuspendedEVSE…)
- Processus de charge (Authorization, NoCommunication…)
- Session
- Disponibilité
- Fonctionnement, état pilote, type de câble, PWM pilote (diagnostic)

### 🔧 Diagnostics
- Les diagnostics incluent maintenant l'état brut de la borne

---

## [1.4.0] - 2026-09-28

### ✨ Nouveaux Capteurs

#### Mesures temps réel (Power Board Meter)
- Puissance réactive (var)
- Puissance apparente réseau (VA)
- Facteur de puissance
- Énergie injectée totale (kWh) — V2G / surplus

#### Configuration
- Contrat V2G
- Profil réseau (GridCodes)
- Arrêt d'urgence
- Topologie réseau (mono/tri)
- Puissance de conception
- Courant max hors ligne
- Déséquilibre de phases

### 🔧 Corrigé
- Diagnostics HA cassés après le refactor des coordinateurs (HTTP 500)

### 📖 Documentation
- README mis à jour (24 capteurs, dashboard énergie injectée)

### Notes
- Merci à [@audrenfr-rgb](https://github.com/audrenfr-rgb) pour la proposition détaillée ([#1](https://github.com/MisterMonk3y/ha-mobilize-powerbox/issues/1)), validée sur API live
- La tension TiC proposée en #1 n'est **pas** exposée par l'API Linky/TiC (vérifié sur PowerBox Verso)
- Passage de 13 à **24** capteurs

---

## [1.3.0] - 2026-02-18

### 🔧 Améliorations de Stabilité

#### Ajouté
- Retry automatique avec backoff progressif (3 tentatives pour l'authentification)
- Conservation des dernières valeurs connues en cas d'erreur temporaire
- Adaptation dynamique de la fréquence de mise à jour selon l'état de la borne
- Mode dégradé automatique (2 minutes) si problèmes répétés
- Compteur d'erreurs consécutives pour détecter l'instabilité
- Gestion spécifique des erreurs `ConnectionResetError`
- Gestion des erreurs `Timeout`
- Méthode `close()` pour fermeture propre des sessions HTTP
- Logs détaillés pour le diagnostic des problèmes

#### Modifié
- Intervalle de mise à jour temps réel : **10s → 30s** (réduction de 66% de la charge)
- Intervalle de mise à jour configuration : **5min → 10min** (réduction de 50% de la charge)
- Timeout des requêtes augmenté : **10s → 20s** (plus tolérant)
- Délai entre les retries augmenté : **2s → 3s** (plus espacé)
- Session HTTP réutilisée avec `Connection: close` pour éviter les problèmes de keep-alive
- Amélioration des messages d'erreur dans les logs

#### Corrigé
- Erreur `Connection reset by peer` causant des échecs d'authentification
- Capteurs devenant "unavailable" lors de micro-coupures
- Surcharge de la PowerBox avec trop de requêtes simultanées
- Absence de gestion des timeouts
- Sessions HTTP non fermées proprement lors du déchargement

### 🔄 Impact

**Charge réseau réduite :**
- Conditions normales : 360 req/h → 120 req/h (-67%)
- Mode dégradé : 360 req/h → 30 req/h (-92%)

**Résilience améliorée :**
- Les erreurs temporaires sont gérées automatiquement
- Les données restent disponibles pendant les déconnexions courtes
- Adaptation automatique pour ne pas surcharger une borne instable

---

## [1.2.0] - 2026-01-14

### 🏗️ Refactoring Architecture

#### Ajouté
- Nouveau fichier `coordinator.py` avec architecture modulaire
- Classe `PowerBoxAPIClient` pour centraliser les appels API
- Classe `PowerBoxRealtimeCoordinator` pour les mesures temps réel
- Classe `PowerBoxConfigCoordinator` pour la configuration
- Dataclass `PowerBoxData` pour structurer les données
- Logs professionnels avec préfixes `[Realtime]` et `[Config]`
- Méthodes utilitaires `get_meter_value()` et `get_config_value()`

#### Modifié
- Refonte complète de `sensor.py` avec pattern `CoordinatorEntity`
- Utilisation de `_handle_coordinator_update()` pour mises à jour automatiques
- Code plus propre et maintenable
- Amélioration de la gestion des erreurs
- Séparation claire des responsabilités

#### Améliorations Techniques
- Pattern standard Home Assistant pour les coordinateurs
- Callbacks optimisés pour les mises à jour d'entités
- Architecture facilitant la maintenance et les évolutions futures
- Conformité aux meilleures pratiques 2024

---

## [1.1.0] - 2026-01-14

### 🎉 Première Release Officielle

#### Ajouté
- Configuration via l'interface graphique (Config Flow)
- Support multilingue (Français / Anglais)
- 13 capteurs :
  - Mesures temps réel : courant, tension, puissance, énergie session, énergie totale
  - Téléinformation Client (TiC/Linky) : courant, puissance
  - Configuration : courant max, limite puissance, modes de charge
- Diagnostics intégrés pour le debug
- Options de reconfiguration sans réinstaller
- Prêt pour HACS
- Compatible tableau de bord énergétique Home Assistant
- Script de test `test_powerbox_api.py`

#### Caractéristiques
- API locale uniquement (aucune connexion cloud)
- Aucun mot de passe en clair dans les fichiers
- Polling optimisé (10s pour temps réel, 5min pour config)
- Support SSL avec option de désactivation
- Device info complet pour Home Assistant

---

## Format des Versions

### Types de Changements

- **Ajouté** : Nouvelles fonctionnalités
- **Modifié** : Changements dans les fonctionnalités existantes
- **Déprécié** : Fonctionnalités qui seront supprimées
- **Supprimé** : Fonctionnalités supprimées
- **Corrigé** : Corrections de bugs
- **Sécurité** : Corrections de vulnérabilités

### Numérotation

- **MAJOR** (1.x.x) : Changements incompatibles avec les versions précédentes
- **MINOR** (x.1.x) : Nouvelles fonctionnalités compatibles
- **PATCH** (x.x.1) : Corrections de bugs compatibles

---

## Liens

- [Projet GitHub](https://github.com/MisterMonk3y/ha-mobilize-powerbox)
- [Signaler un bug](https://github.com/MisterMonk3y/ha-mobilize-powerbox/issues)
- [Guide de contribution](CONTRIBUTING.md)
