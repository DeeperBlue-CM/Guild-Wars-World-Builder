# GWWB · World Recorder for Py4GW Reforged

**Experimental.** The widget opens **GWWB — World Recorder**. One **Start Recording** captures everything the host reports around you at the same time: your own character, party members, NPCs, enemies, summons and objects, plus combat events, across map changes. Nothing records until you press the button. Nothing is uploaded or shared. The archive contains no game files, Py4GW libraries, keys or recordings.

1. Enable **GWWB | World Recorder** in the Py4GW widget list. Inside Py4GW the game is the source. Outside it, or when the host cannot be read, the window says so and uses **[SIM] Simulation**, which is invented data.
2. Press **Start Recording**, play, then press **Stop & Save** and wait for **Saved locally**.
3. Recordings are in `%LOCALAPPDATA%/GWWB/sessions/py4gw-reforged/` (`saved`, `partial`, `journal`). Keep them private.

Read [the user guide](../../../docs/world-recorder-ui.md) for every state and recovery step, [the session format](../../../docs/world-session.md) for the data, and [the field test](../../../docs/field-test-world-recorder.md) for the first in-game check. An aggregate report that holds no names, coordinates or paths is available with `python -B tools/py4gw/session_report.py <manifest.json>` from the repository root.

What is not recorded: other players (they are left out before anything is written), account details, chat, guild text and pet names. Unknown stays unknown: a missing profession, weapon or health value is never written as zero, a disappearance is not a death and a first sighting is not a spawn.

**Details → Simulation mode** switches to the invented world and is remembered in `%LOCALAPPDATA%/GWWB/recorder.json`. **Details → Legacy visit plans** opens the older planned-visit notebook described below. The two do not share files.

## Legacy visit plans (French)

The rest of this guide documents the older notebook, which records one category per planned visit. It is kept for existing plans and reservations until a tested migration exists.

### GWWB · Carnet de visites

**Détail du relevé** · Pendant une visite enrichie Reforged, ce bouton distingue le dernier relevé du cumul de visite. Les fractions comptent les PNJ retenus, y compris ceux qui partagent un nom. Le délai affiché est l’âge maximal des profils en cache au moment du relevé. Une main sans modèle connu peut être illisible. Les conditions indirectes sont réparties entre preuves au dernier relevé, preuves antérieures et absence de preuve. Une preuve antérieure ne permet pas de dater la fin de la condition. Ces indicateurs locaux ne contiennent aucun nom ni identifiant et ne changent pas le fichier de visite.

**Version expérimentale · Simulation locale par défaut.** Le widget utilise le gestionnaire de Reforged. Aucune connexion au jeu, bibliothèque Py4GW, clé ou donnée de visite n’est livrée dans l’archive. Un essai limité a permis de relire des visites PNJ et ennemis sur deux cartes. La couverture complète reste à vérifier.

## Enregistrer sur la carte actuelle

Dans une installation Reforged autorisée, vérifier le bandeau **Py4GW Reforged**. Si le carnet indique **Simulation** en mode local, choisir **Ouvrir mon plan réel**. Ce bouton ne démarre aucune visite. Il réutilise le plan existant ou prépare huit missions sur les cartes 280 et 430 si le dossier réel est vide. Un plan illisible ou un dossier incomplet nécessite une vérification.

Rejoindre une carte du plan et choisir **Enregistrer les PNJ** ou **Enregistrer les ennemis**. Le bouton réserve la visite si nécessaire. Une seule catégorie est enregistrée à la fois. Attendre **Visite en cours** puis choisir **Terminer et déposer** avant de changer de carte. Après le dépôt, régénérer **Atlas hors ligne**. En cas d’échec au démarrage, consulter le code local dans `%LOCALAPPDATA%/GWWB/widget-status.json`.

## Parcours

**Journal enrichi** · Les missions PNJ et ennemis produisent une visite v4 en simulation et avec la source Reforged. Pour essayer les 32 types d’action en simulation, réserver la carte 16, démarrer et laisser tourner au moins 15 secondes avant de terminer. Ouvrir l’atlas, choisir la visite puis **Journal**. Filtrer par action, sélectionner un impact et suivre un des repères. La fiche précise les dernières mesures et les révisions du profil. Les échanges et les quêtes sont aussi datés. Une condition inconnue reste distincte d’une condition absente.

1. Dans une installation Reforged déjà autorisée, la structure attendue est `Widgets/WorldBuilder/.widget`, `Widgets/WorldBuilder/GWWB.py` et le sous-dossier `gwwb_world`. Garder les fichiers groupés, sans remplacer une installation existante. Aucune commande serveur ni service supplémentaire.
2. Sans réglages, le carnet démarre en **Simulation · Dépôt local**. À la première ouverture, il crée cinq missions fictives sous `%LOCALAPPDATA%/GWWB/plans/synthetic/plan.json`. Un plan existant reste intact. Pour compléter un ancien plan de quatre missions, reprendre seulement la ligne de la carte 16 de `plan.example.json`.
3. Choisir **Libres**, filtrer sur la carte **16** pour les trajectoires ou **14** pour les dialogues, puis cliquer sur **Réserver**. Une réservation reste attribuée jusqu’à libération ou dépôt. Actualiser pour récupérer les changements des autres postes. Le nom de carte vient du catalogue de l’hôte si disponible. Seul le numéro est conservé.
4. Choisir **Mes visites** puis **Démarrer**. Laisser défiler plusieurs échantillons, par exemple pour suivre les deux ennemis simulés de la carte 16. Les lectures s’effectuent environ toutes les 500 ms. Sans observation, annuler puis libérer la réservation si nécessaire.
5. **Terminer et déposer** conserve d’abord le fichier sur le poste, puis tente le dépôt dans le dossier du plan. En cas d’échec, vérifier le disque, la réservation et la disponibilité du dossier puis choisir **Réessayer**. Cette reprise fonctionne également après redémarrage si la copie locale a été enregistrée.
6. Après le premier dépôt, choisir **Atlas hors ligne** sous **Actualiser**, une fois le carnet disponible. Ouvrir dans un navigateur le fichier indiqué sous `%LOCALAPPDATA%/GWWB/visits/<source>/<empreinte du chemin>/Atlas.html`. Relancer la génération pour inclure les derniers dépôts. Elle remplace le HTML précédent de cette destination. Le fichier contient les observations et les libellés locaux. Le garder privé.
7. Choisir la carte et la visite dans l’atlas. Faire défiler le rejeu, afficher les trajectoires et basculer entre 2D et 3D. Sur la carte, les flèches déplacent la vue, **+** et **−** règlent le zoom, **R** recentre. La barre du plan compte les dépôts. La couverture réelle reste à examiner.

## Configuration privée

Aucun fichier de réglages n’est nécessaire pour la simulation locale. Les réglages facultatifs se trouvent dans `%LOCALAPPDATA%/GWWB/settings.json`. Ils sont lus à l’activation. Terminer la visite avant tout changement. Pour une simulation d’équipe, indiquer un dossier **existant**, par exemple un lecteur d’équipe monté directement sur le serveur.

```json
{"source":"synthetic","team_folder":"Z:/GWWB/Essai"}
```

Utiliser `null` pour un plan individuel. Le dossier individuel est `%LOCALAPPDATA%/GWWB/plans/<source>`. En mode partagé, tous les participants utilisent le même dossier contenant `plan.json`. Le coordinateur peut partir de `plan.example.json`. Ne pas mettre `settings.json`, `owner.key` ou l’arborescence privée du poste dans le dossier d’équipe.

La valeur de source `py4gw-reforged` est réservée au périmètre explicitement autorisé après revue des données et permissions. Fournir un plan validé séparément. Le mode connecté ne crée aucun plan réel par défaut. Il nécessite la carte attendue et refuse les données non disponibles. Aucune action automatique sur le jeu.

Exemple pour le pilote individuel avec un plan dans `%LOCALAPPDATA%/GWWB/plans/py4gw-reforged/plan.json`.

```json
{"source":"py4gw-reforged","team_folder":null,"quest_ids":[]}
```

Le carnet écarte les joueurs. En visite PNJ, il relève les alliés non joueurs (1), les neutres (2) et le groupe commun aux PNJ et aux miniatures (6), même sans quête et sans dialogue. Le groupe 6 peut inclure des miniatures. Les ennemis (3) ont leur propre visite. Le compteur indique les présences retenues au dernier relevé. Un point d’interrogation signale une liste indisponible. Les anciennes visites ne permettent pas de reconstituer les présences écartées. Le profil conserve les professions et le niveau à la première vue, puis leurs changements lors des contrôles périodiques ou déclenchés.

**Noms** · Les visites conservent uniquement des références numériques simples de la table de textes. Les noms composés et les sources ambiguës restent inconnus. Pour rechercher des libellés locaux dans le journal, ajouter `"local_names": true` aux réglages Reforged. Générer l’atlas sur le même poste avant de fermer le carnet. Le cache contient au plus 32 visites nommées de la session et 4 096 références par visite. Un libellé contradictoire est masqué. Garder le HTML privé. Une nouvelle génération après redémarrage peut ne montrer que les numéros.

**Équipement** · Les neuf emplacements peuvent être lus sur une table de modèles compatible. La version examinée déclare des éléments de 19 octets côté Python et de 16 octets côté natif. Le carnet écarte cette table. Il vérifie séparément les deux mains via PyItem si les données sont disponibles. Seuls les numéros de modèles confirmés sont conservés. Une absence de valeur ne signifie pas que l’emplacement est vide.

**Conditions** · Le saignement est un état direct. Pour la cécité, la brûlure, la maladie, la stupeur, la faiblesse et l’armure brisée, le carnet recherche les compétences dans les effets du groupe. Seule une correspondance positive confirme l’état. Le journal distingue les indices visuels d’une condition attestée. Un indice 29 est commun à la faiblesse et à l’armure brisée. Les PNJ hors groupe peuvent rester entièrement inconnus pour ces six conditions.

Les compteurs de la visite indiquent les références de nom distinctes, les emplacements renseignés au moins une fois et les conditions ayant reçu une preuve. Ils ne mesurent pas la couverture de la carte. Mettre à niveau les lecteurs avant le pilote, les anciennes versions refusent les nouvelles preuves de condition.

La lecture des actions exige une file `PyAgentEvents` déjà active et l’horloge `PySystem`. GWWB ne vide jamais cette file. Une action implique uniquement des références locales stables. Un autre lecteur, une saturation, une entité de passage ou un événement tardif peuvent laisser des trous. Le compteur ne mesure pas les pertes. Les ouvertures de dialogue ne prouvent aucun choix.

## Quêtes et dialogues

Exemple de réglages fictifs pour illustrer les deux clés facultatives. En simulation, le scénario fournit lui-même les quêtes et libellés. Seule la source Reforged exploite ces deux options.

```json
{
  "source": "synthetic",
  "team_folder": null,
  "quest_ids": [4, 5],
  "dialogue_catalog": [
    {"id": 9, "text": "Le passage est ouvert.", "choices": [{"id": 17, "text": "Entrer"}]}
  ]
}
```

- **Quêtes** · Sans `quest_ids`, aucune lecture de quête. Pour les seuls numéros configurés, le carnet indique `completed` si la fin est attestée, `active` si la quête est sélectionnée et non terminée, `unknown` sinon. Une source indisponible peut donner `null`. L’absence de sélection ne prouve pas l’état `absent`. Le contexte et la difficulté du plan restent déclaratifs.
- **Dialogues** · La visite Reforged conserve la référence confirmée du dialogue et les numéros des choix observés. Les messages, conversations et libellés de l’hôte sont exclus. Un changement pendant la lecture peut laisser le dialogue inconnu. La sélection reste `null` faute de preuve. Deux écrans successifs ne démontrent pas un choix.
- **Catalogue** · Fournir uniquement des libellés autorisés ou fictifs. L’atlas associe chaque choix au numéro de son dialogue. Il complète une copie d’affichage sans modifier les visites ni ajouter les choix absents des observations. Un texte inconnu peut rester `null`. Les identifiants sont positifs et uniques dans chaque liste.

## Organiser le plan

- `map_id` est le numéro de carte. `category` vaut `npc` pour les PNJ, `gadget` pour les objets interactifs, `dialogue` pour un dialogue confirmé ou `enemy` pour les ennemis non joueurs. Le plan reste en version 1. Les visites enrichies utilisent la version 4. Pour les autres missions, une visite courte terminée utilise la version 2 et une visite segmentée ou interrompue la version 3. Les anciennes restent lisibles.
- `context` distingue les conditions prévues et `slot` autorise une répétition volontaire. Ces trois entiers sont positifs. Pour une deuxième observation indépendante, ajouter un autre numéro de visite. Ne jamais réaffecter un ancien quadruplet à une autre mission.
- Les dossiers `synthetic` et `py4gw-reforged` séparent les résultats sous la racine du plan. Un fichier `<carte>-<catégorie>-<contexte>-<visite>.json` représente un dépôt. Les fichiers `.claim` contiennent une empreinte de réservation et les `.lock` servent aux accès concurrents. Chaque nouvelle réservation possède une génération distincte. Mettre à niveau tous les postes ensemble, les anciens lecteurs ne connaissent pas ce marqueur. Une mission endommagée est isolée lors de l’actualisation. Le numéro de carte seul ne définit pas un doublon.
- Utiliser un partage de fichiers direct entre postes de confiance, avec droits d’accès gérés sur le serveur, verrous et publication atomique. Un dossier à synchronisation différée ne suffit pas. Le script ne fournit aucun serveur HTTP. Vérifier les garanties sur le serveur choisi avant usage collectif.

## Fonds de carte locaux

Le carnet reprend le principe de [GWSMController](https://github.com/Jonathan-Greve/GWSMController) de Jonathan Bjørn Greve. Il superpose les observations aux fonds existants de [GuildWarsMapBrowser](https://github.com/Jonathan-Greve/GuildWarsMapBrowser) du même auteur. Le code de lecture des exports est indépendant. Aucun fichier du jeu, modèle, texture ou programme amont n’est livré. Utiliser uniquement des fichiers locaux fournis et autorisés. L’atlas résultant inclut les fonds importés et doit rester privé.

Le bouton **Atlas hors ligne** recherche un dossier privé `%LOCALAPPDATA%/GWWB/maps/<source>`. Par exemple pour la simulation, créer `maps/synthetic` uniquement si des fonds sont disponibles. La ligne de commande accepte le même dossier avec `--maps <dossier>`. Sans dossier, l’atlas utilise une grille. Une association absente pour une carte laisse cette carte sur grille. Un fichier déclaré manquant ou invalide bloque la génération et préserve le dernier HTML.

Dans le dossier des fonds, `index.json` associe explicitement les identifiants du plan aux numéros de fichier de GWMB. Exemple fictif avec trois variantes indépendantes.

```json
{
  "version": 1,
  "maps": [
    {"map_id": 12, "filehash": 987654},
    {"map_id": 13, "filehash": 91, "png": true, "z_sign": -1},
    {"map_id": 14, "filehash": 92, "terrain": false, "png": true, "bounds": [-800, -400, 600, 700]}
  ]
}
```

- Carte 12, terrain seul dans `map_987654.json`. Les sommets et triangles fournis servent aux deux vues. Le dossier `maps` généré par la démo contient cette variante.
- Carte 13, terrain dans `map_91.json` et vue orthographique dans `map_texture_0x5B.png`. En 2D le PNG est prioritaire. Utiliser la vue du dessus, sans perspective. Le fichier `atlas_91.png` contient des textures et ne convient pas. Le réglage facultatif `z_sign` vaut 1 par défaut. Choisir −1 uniquement si des repères connus confirment l’inversion des altitudes de la visite par rapport au terrain.
- Carte 14, image seule dans `map_texture_0x5C.png`. Les bornes indiquent gauche, bas, droite et haut en coordonnées de visite. Elles sont obligatoires pour une image seule et remplacent le cadrage estimé quand un terrain accompagne l’image. Pour contrôler le calage, comparer plusieurs repères non alignés, notamment aux extrémités. Un numéro de fichier ne prouve aucune correspondance avec le numéro de carte.

**Tracer** active le dessin en 2D. Chaque clic ajoute un sommet. Au clavier, déplacer le fond avec les flèches et valider le centre avec Entrée. La flèche courbe retire le dernier point. Terminer avec Échap ou **Terminer**. Dans **Exporter**, sauvegarder les **Tracés manuels** avant fermeture. **Recharger des tracés** accepte un fichier de même source, avec les mêmes cartes et empreintes des fonds. L’export en unités X et Y ne contient aucune image. Le plan du tracé est le filtre choisi au premier point. Les tracés restent séparés des observations.

La version 2 des tracés vérifie aussi le cadrage, le sens de l’altitude et les axes. Les anciens fichiers sans calibration restent à conserver avec leur atlas d’origine. Un import incompatible exige de revoir les repères avant de retracer la ligne. Le déplacement et le zoom de la vue ne changent pas le calage.

## Interpréter et exporter

Les positions sont ponctuelles et gardent les unités de la source. Une altitude ou un plan inconnu diffère de zéro. Les positions des agents ne servent jamais à fabriquer un terrain. Une première observation ne prouve pas une apparition, une disparition ne prouve pas un décès. Les groupes, circuits et effets possibles de quête restent des hypothèses.

Dans **Dialogues**, une succession d’écrans avec choix inconnu peut recevoir une hypothèse manuelle. L’export de l’analyse l’inscrit dans `manual_branches` avec l’empreinte et les deux instants concernés. Cette hypothèse ne modifie ni les choix observés ni la visite. La conserver par export avant de fermer l’onglet.

**Exporter** propose l’analyse avec ses preuves et les missions manquantes en JSON. Pour préparer un aperçu supplémentaire de placements statiques, lancer ces commandes depuis le dossier contenant `GWWB.py`. Adapter les chemins à des entrées synthétiques déjà revues.

```powershell
$plan = Join-Path $env:LOCALAPPDATA 'GWWB/plans/synthetic'
python -B -m gwwb_world.atlas $plan "$env:LOCALAPPDATA/GWWB/Atlas.html"
python -B -m gwwb_world.atlas $plan "$env:LOCALAPPDATA/GWWB/Revue.html" --review .\revue.json --baseline .\reference.json
```

La première commande suffit pour le rejeu. La seconde exige une revue structurée approuvée portant sur une carte, un contexte et une révision cible. `--baseline` est facultatif et sert à comparer le sous-ensemble fourni. Le modèle de revue est décrit par `gwwb_world/kryta_export.py`. L’atlas propose le rapport des exclusions et, si disponible, `agents.json`. Seuls les placements synthétiques revus avec métadonnées compatibles peuvent être retenus. Les comportements, dialogues et conditions de quête ne sont pas exportés vers la cible. Aucun déploiement, envoi ou test serveur.

Pour un plan Reforged autorisé, la commande de rejeu accepte `--source py4gw-reforged` et `--catalog .\catalogue.json`. Ce dernier fichier contient la liste `dialogue_catalog` seule. Ne pas fournir le fichier de réglages complet.

## Couverture et avis dans l’atlas

Dans **Couverture par secteur**, choisir le contexte, la catégorie et le plan. La grille de 25 secteurs compte les cases qui contiennent au moins un point d’entité observé. Les cases vides restent à examiner. La surface accessible et la visibilité demeurent inconnues. Utiliser les flèches dans la grille, puis **Voir la preuve**. **Exporter ces secteurs** conserve les limites, le filtre et les références. Les points sans plan sont isolés.

Dans les simulations, **Donner un avis** ouvre la fiche d’une patrouille, d’un groupe, d’une condition de quête ou d’un dialogue. Examiner la preuve et les éventuels contre-exemples, puis choisir un avis. **Annuler le dernier avis** rétablit l’état précédent de cette fiche, en conservant l’historique. Ces avis restent distincts des hypothèses de dialogue, des tracés et des décisions de placement.

**Enregistrer tous les avis** produit `avis.json`. Le conserver avant de fermer l’onglet. Dans **Exporter**, choisir **Recharger les avis** pour reprendre sur le même ensemble ordonné de visites et de résultats. Un historique divergent, tronqué ou reformaté est refusé. Le journal accepte 5 000 avis et réserve la place de leurs annulations. Aucun transfert automatique ni signature du relecteur.

Pour les fichiers déclarés Reforged, le lecteur conserve la compatibilité v1/v2 et valide les segments v3. Les données de l’adaptateur actuel ne permettent pas d’établir qu’un bouton a été choisi ou qu’une quête est absente. Toute déclaration de ce type est signalée dans **À vérifier** et comptée dans `unsupported_source_samples`. L’analyse et l’affichage la traitent comme inconnue. Le fichier d’origine est inchangé.

## Enregistrement des changements

La v4 utilise un manifeste JSON et des segments voisins `.gws` dès la première visite. Garder ces fichiers ensemble et employer la même version du carnet sur tous les postes. Le début d’une présence contient sa fiche et son état connus. Ensuite, seuls les changements sont conservés avec les vérifications de fiche, les horodatages et chaque événement. Deux impacts identiques ne sont jamais fusionnés. Un départ signale une perte de visibilité. Un retour reçoit une nouvelle référence locale.

Le journal de l’atlas permet de comparer des modèles d’une visite à l’autre. Les numéros locaux ne prouvent aucune identité commune. Pour une longue visite, le kit source propose `python -B tools/py4gw/replay_delta.py <visite.json> --at 1500 --window 500` depuis la racine du dépôt. Les deux paramètres sont en millisecondes. La commande restitue les entités visibles au dernier relevé et les événements de la fenêtre, après avoir contrôlé toute la visite. La borne finale ne peut dépasser le dernier relevé.

## Reprise et limites

En v4, **Sur disque** indique les relevés synchronisés. **En attente** compte ceux que le carnet peut encore perdre lors d’un arrêt brutal. Le journal est écrit dans l’ordre en arrière-plan avec au maximum 32 mesures et 16 Mio en attente. En cas de saturation ou d’erreur, la visite est interrompue sans dépôt. Laisser finir la synchronisation après **Terminer**. Si un relevé ou une écriture prend au moins 500 ms, le carnet indique la phase la plus lente, le temps écoulé et le temps processeur du fil concerné. Ces diagnostics locaux disparaissent au prochain démarrage de visite.

La jauge suit le segment courant. Le budget de 16 Mio par fichier réserve 512 octets à l’en-tête. À 80 %, le carnet prévient que la rotation approche. Si la prochaine mesure ne tient plus, il ferme le segment et continue automatiquement. Une mesure isolée trop grande ne peut pas être divisée.

En v3 et v4, garder le fichier `.json` et tous ses voisins `.gws` ensemble. Une mission compte pour un seul dépôt. Le lecteur vérifie l’ordre, la session, les empreintes et le dernier instant. Un partiel reste refusé au dépôt même après renommage. Une fin de journal récupérée reste incertaine, y compris si toutes les lignes restantes sont lisibles. Les anciens formats v1 et v2 ne permettent pas de vérifier a posteriori le type de clôture.

Chaque poste garde sa propre clé aléatoire `owner.key`. La perdre empêche de reprendre ses réservations. Ne jamais la publier. En cas de réservation orpheline, le coordinateur vérifie l’arrêt de l’ancien poste et le contenu du dépôt avant toute réattribution. Aucune expiration automatique.

Sous `%LOCALAPPDATA%/GWWB/visits/<source>/<empreinte du chemin>`, une seule instance du carnet peut utiliser une destination locale à la fois. Après mise à niveau, rouvrir d’abord la configuration d’origine pour retrouver une ancienne file. Sur Windows, les changements de casse partagent le même verrou. Deux anciennes files restent accessibles séparément avec leurs chemins d’origine. Conserver ensemble `owner.key`, les fichiers privés `.binding` et les visites. Un lecteur monté, un chemin réseau UNC et une jonction peuvent désigner des dossiers de reprise distincts. Garder la même convention de chemin.

| Dossier | Action |
|---|---|
| `journal` | Laisser le carnet vérifier au démarrage les lignes écrites et synchronisées. En cas de dommage, il conserve l’original en `.damaged` et récupère seulement la partie vérifiée avant le défaut. Un contexte seul reste privé en `.context`, avec ses éventuels segments. |
| `partial` | Examiner les visites interrompues ou récupérées. Elles ne sont jamais déposées automatiquement. Refaire la visite complète pour remplir l’objectif. |
| `pending` | Vérifier le disque et le partage, puis **Réessayer**. Garder les fichiers `.reservation` avec la file. Un arrêt après publication peut exiger une nouvelle confirmation du même fichier. Un fichier invalide est signalé, ignoré et laissé en place pour examen. |
| `archive` | Les dépôts sont confirmés. Les copies locales restent disponibles pour le contrôle. |
| `conflicts` | La réservation ou le dépôt a changé. Comparer les visites par empreinte avec le coordinateur. Préserver la version partagée. Les autres missions restent accessibles. |

Le carnet valide chaque échantillon avant son écriture locale. Une mesure non écrite ou en cours de synchronisation peut être perdue. Un chargement, une rupture détectée, une incohérence de carte ou d’horloge pendant le relevé ou un retard supérieur à 1,5 s interrompt la visite. En cas d’erreur disque, réessayer la sauvegarde avant de fermer. Aucun enregistrement vide ne clôt une mission. Les absences et les pertes invisibles restent inconnues.

Dans l’atlas, **Exporter** puis **Qualité des visites** produit `qualite.json` pour les visites déposées. Pour examiner une seule visite, y compris partielle, ouvrir un terminal dans le dossier de `GWWB.py` et lancer `python -B -m gwwb_world.quality <fichier.json>`. Le bilan cite le SHA-256, les échantillons vides, les données inconnues, les horodatages identiques et les intervalles au-delà de 3 secondes. Les pertes de la source restent `null`. Un intervalle suspect ne donne pas le nombre de mesures manquantes.

Pour le contrôle hors ligne dans le dépôt GWWB, utiliser `cargo run --locked --offline -- visit <chemin-du-fichier.json>`. Le lecteur vérifie la structure et calcule une empreinte. Il n’authentifie pas l’auteur.
