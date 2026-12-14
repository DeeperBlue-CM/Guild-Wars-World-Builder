# GWWB · Essai Reforged sur une carte

**État du kit** · Les contrôles hors jeu utilisent des données fictives. Un essai limité sur deux cartes a confirmé le dépôt et la relecture de visites PNJ et ennemis. Les autres environnements, les droits d’utilisation et la fidélité des différents champs restent à vérifier. Ce kit ne lance aucun client. Le widget démarre en simulation sans configuration existante. Garder les réglages réels hors du dépôt de code.

## 1. Préparer hors jeu

Extraire le kit dans un dossier privé. Dans ce dossier, avec Python 3.11 ou ultérieur, utiliser une copie de la racine Reforged qui contient `Py4GWCoreLib` et `stubs`. Les scripts de préparation n’importent aucun module du jeu.

```powershell
python -I -B check_reforged.py "D:\Copie-Reforged"
python -I -B pilot.py prepare "Essai" --map-id 12 --local-names
python -I -B pilot.py report "Essai"
```

Le chemin et la carte 12 sont des exemples. Remplacer le numéro par celui de la carte retenue. La préparation exige un dossier neuf. Elle y dépose un plan et un exemple de réglages inactif. Les quatre missions couvrent les PNJ et les ennemis dans deux contextes. Pour plusieurs cartes, répéter `--map-id`. Le premier rapport doit trouver les missions manquantes et rendre le code 2.

Le contrôle statique vérifie les signatures, les types exposés et le décodeur facultatif. Sur les sources étudiées, la taille d’une entrée d’équipement diffère entre Python et C++ (19 et 16 octets). GWWB ignore ce tableau et tente séparément la résolution des deux mains. L’absence de fichiers de déclarations empêche certaines vérifications. Vérifier la révision avant de conclure à une indisponibilité en jeu.

**Confidentialité** · Omettre `--local-names` pour garder seulement les numéros de table. Avec l’option, le prochain atlas privé peut contenir les libellés simples résolus localement pour les 32 dernières visites nommées de la session. Le créer avant de désactiver le carnet. Le cache de libellés disparaît à la fermeture. Une régénération ultérieure peut remplacer les noms par leurs numéros. Ne pas partager le HTML. Aucun libellé de PNJ dans le plan, les visites, les segments ou le rapport. Une entrée composite, ambiguë ou non résolue peut rester inconnue.

## 2. Mettre en place le pilote autorisé

1. Confirmer avec le propriétaire les postes, la carte, les contextes, les champs autorisés, les règles du service et la destination. Noter la version Reforged et le résultat du contrôle. Garder les anciennes installations et les réglages à part. Ne pas écraser un plan existant ou une file en attente.
2. Sur un profil dédié de l’installation Reforged autorisée, reprendre uniquement le dossier `Widgets/WorldBuilder` du kit. Garder les scripts de préparation à l’extérieur du gestionnaire. Vérifier la simulation avec un profil sans réglages avant toute sélection réelle.
3. Fermer le carnet. Pour un essai individuel, placer une copie du seul `plan.json` sous `%LOCALAPPDATA%/GWWB/plans/py4gw-reforged/`. Pour deux postes, placer seulement le plan dans un dossier d’essai neuf accessible directement aux deux postes, avec verrous et publication atomique. Dans chaque copie privée de `settings.example.json`, mettre le chemin absolu de ce dossier dans `team_folder`, ou garder `null` pour l’essai individuel.
4. Activer ces réglages seulement pour l’essai convenu, sous `%LOCALAPPDATA%/GWWB/settings.json`. Chaque poste garde sa propre clé. Laisser `quest_ids` vide sauf sélection explicite. À la réouverture, vérifier **Py4GW Reforged**, la carte et la destination. Une carte incorrecte doit empêcher le démarrage. Aucun lecteur d’événements n’est activé ni vidé par GWWB.

## 3. Scénario de contrôle

| Phase | Manipulation manuelle | Critère observable |
|---|---|---|
| A · contexte 1 | Réserver la mission PNJ. Depuis B, actualiser et vérifier la réservation. Démarrer depuis A, observer pendant au moins 35 s un allié du groupe et si possible un PNJ hors groupe. | La fiche initiale contient les données connues. Un contrôle après 30 s ne duplique pas une fiche inchangée. Aucun joueur parmi les observations. |
| A · noms et mains | Comparer les fiches à l’affichage autorisé. Si un changement d’objet intervient naturellement, repérer son instant. | Référence de nom simple ou inconnu. Libellé privé seulement si l’option est active et la table prête. Les références de modèles vérifiées peuvent changer. Une valeur indisponible reste inconnue. |
| A · effets | Sur un allié du groupe, relever séparément les conditions visibles avec leur heure relative et le repère local. Examiner aussi une mission ennemis. | Compétences vérifiées pour cécité 479, brûlure 480, maladie 483, stupeur 485, faiblesse 486, armure brisée 2077. Une condition non rencontrée reste à tester. Hors groupe, un indice visuel 29 reste ambigu. Aucun choix déduit et aucun état négatif sur perte de preuve. |
| A · clôture | Terminer sans changer de carte. Laisser finir la synchronisation, vérifier le dépôt, créer l’atlas sur le même poste. | Pas de relevé en attente. Consulter **Journal**, chercher un libellé, suivre le repère et revenir avant la transition. Comparer les numéros et les instants aux observations manuelles. |
| B · contexte 2 | Lors d’un essai à deux postes, changer une seule condition de contexte documentée. Réserver les deux missions de contexte 2 séparément. Pendant une visite, rendre le seul partage d’essai indisponible côté B, puis terminer. | Le dépôt reste en attente, aucune seconde réservation. Après rétablissement du partage et réouverture du carnet, choisir **Réessayer**. Chaque mission est déposée une seule fois. |
| Rupture | Sur une mission encore libre, vérifier une transition de carte pendant la visite avant de la refaire au bon endroit. | Visite partielle locale, sans dépôt. Aucun lien d’identité à travers la rupture. Vérifier le dossier privé avant toute reprise. |

Un chargement, une rupture de plus de 1,5 s ou une saturation de la file locale doivent interrompre la visite. En cas d’anomalie, arrêter l’essai et préserver le journal local. Noter les indications du carnet sur le temps du relevé et de l’écriture. Une file de combat inactive ou consommée par un autre lecteur peut masquer des événements. Le nombre de pertes reste inconnu.

## 4. Relire hors jeu

### Retrouver la trace d’un essai

Fermer le carnet, puis lancer cette commande PowerShell dans le dossier du kit avec le chemin absolu de la racine privée GWWB sur un disque local. On peut aussi désigner une copie stable de cette racine.

```powershell
python -I -B pilot.py diagnose "$env:LOCALAPPDATA\GWWB"
```

Le diagnostic ne démarre aucun hôte et ne tente aucune récupération. Le JSON ne contient ni chemin, ni identifiant, ni nom. Commencer par vérifier `settings` et `plan`. Le mode individuel attendu donne `local` et `readable`. En mode `shared`, le dossier d’équipe reste ignoré et le plan prend la valeur `shared_unchecked`. Un champ `deposits` à `null` signifie que le nombre de dépôts reste inconnu. Avec des réglages absents, invalides ou en simulation, un ancien plan Reforged local peut encore être lisible.

| Valeur de `stage` | Interprétation et suite |
|---|---|
| `no_evidence` ou `plan_only` | Aucune trace locale de démarrage relevée, même si le plan est prêt. Vérifier le profil et l’emplacement choisis. Ce résultat ne permet pas de désigner une cause de blocage. |
| `owner_only` ou `initialized` | La clé du carnet seule peut provenir de la simulation. Un dossier de destination Reforged indique une initialisation au moins partielle. Aucun des deux ne prouve le début d’une visite. |
| `local_traces` | Conserver intacte une copie privée avant toute reprise. Examiner les compteurs de journaux, contextes seuls, journaux endommagés, visites partielles, dépôts en attente et conflits. |
| `review_deposits` | Au moins un dépôt du plan est illisible ou sa cadence demande vérification. Examiner le détail avec `report`. |
| `verified` | Au moins une visite du plan local a passé la relecture. Vérifier aussi les missions manquantes et l’atlas. |

`stage` résume le premier point à traiter. Lire aussi `traces` et `deposits` quand plusieurs états coexistent. Les compteurs de traces agrègent toutes les destinations Reforged du poste, y compris les anciennes. Ils reposent uniquement sur la présence des fichiers. `atlases` compte les fichiers HTML sans les ouvrir. Ils peuvent être anciens. Seuls les dépôts prévus par le plan local passent la relecture des segments.

Code 0 en mode local avec `verified`, même si des missions restent à faire. Code 2 si une vérification complémentaire est nécessaire. Code 1 pour un chemin refusé ou un échec d’accès empêchant le diagnostic.

### Contrôler toutes les missions

Lancer `python -I -B pilot.py report "dossier-du-plan"` sur une copie locale du dossier contenant le plan et le sous-dossier `py4gw-reforged` avec les manifestes et tous les segments voisins. Le rapport lit les missions dans l’ordre du plan. Il ne modifie aucun fichier. Il ne contient ni chemin, ni modèle, ni nom, ni identifiant de joueur.

- Code 0 si toutes les missions ont une visite complète relisible et au moins deux mesures sans intervalle supérieur à 1,5 s. Cela ne valide automatiquement ni la provenance ni la couverture.
- Code 2 en présence de missions manquantes, de mesures insuffisantes, d’intervalles à examiner ou de visites invalides. Code 1 pour un problème de préparation ou de plan.
- `named_revisions` et `slot_revisions` comptent les révisions renseignées. `positive_observations` compte les relevés d’entités où la condition est attestée. Ces nombres ne comptent ni des individus uniques ni des applications. Zéro signifie qu’aucune preuve n’a été recueillie. `visual_hints` compte les indices visuels, séparément.

Si les sources du kit Rust sont disponibles, comparer chaque résumé avec `cargo run --locked --offline -- visit "chemin-du-manifeste.json"`. Pour le calage, comparer des repères connus sur un fond local autorisé. Sans fond calibré, noter ce point comme non vérifié.

**Retour attendu** · Version du widget et de Reforged, contexte A/B, résultats par champ, écarts temporels, résultat des essais de rupture et de reprise, anomalies anonymisées, avis de poursuite. Arrêter en cas de donnée de joueur, attribution incertaine traitée comme certaine, corruption ou dépôt d’un partiel. Après l’essai, désactiver le carnet et restaurer la configuration antérieure une fois les écritures terminées. Conserver les données de test uniquement dans le périmètre privé autorisé.
