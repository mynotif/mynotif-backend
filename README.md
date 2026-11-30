# OrdoPro backend

[![Tests](https://github.com/mynotif/mynotif-backend/actions/workflows/tests.yml/badge.svg)](https://github.com/mynotif/mynotif-backend/actions/workflows/tests.yml)
[![codecov](https://codecov.io/github/mynotif/mynotif-backend/graph/badge.svg?token=RPS12B9119)](https://codecov.io/github/mynotif/mynotif-backend)
[![Deployment](https://github.com/mynotif/mynotif-backend/actions/workflows/deployment.yml/badge.svg)](https://github.com/mynotif/mynotif-backend/actions/workflows/deployment.yml)

## URLs

- :tada: https://api.ordopro.fr/
- :memo: https://api.ordopro.fr/swagger/
- :memo: https://api.ordopro.fr/redoc/
- :goal_net: https://andre-5t.sentry.io/issues/?project=6257099

## Install

Install Python 3.13 and uv 0.11.12 first. `make` checks the uv version. From a
clean checkout, the development environment is synchronized from the committed
`requirements-dev.txt` lock, including the editable local package and production
pins in `requirements.txt`:

```sh
make virtualenv/test
cp .env.example .env
```

## :tada: run

```sh
make run/dev
```

## :test_tube: test

```sh
make unittest
```

## Continuous integration and deployment

Pushes and pull requests run the `Tests` workflow with read-only repository
permissions. It installs dependencies, runs lint and the synthetic pytest suite,
and checks for missing migrations against disposable in-memory SQLite. It does
not need AWS credentials or a remote database. External services are mocked in
the tests; Sentry and instance-metadata credential lookup are disabled. CI rejects
`.env` files in the checkout and its ancestor directories before loading settings.
Dependency and tooling downloads still require network access. CI pins uv 0.11.12
and caches uv downloads by the requirements files. The dev lock pins Ruff and
the other Python test tools. It is generated for Python 3.13.

Coverage is generated locally as `coverage.xml` and HTML by `make unittest`; CI
no longer uploads it to Codecov or uses its token. The badge above is historical.
SQLite tests do not establish PostgreSQL or production compatibility. To reproduce
the checks, use a clean checkout without a `.env`, Python 3.13, uv 0.11.12,
Terraform and Node:

```sh
make virtualenv/test
make lint
DATABASE_ENGINE=django.db.backends.sqlite3 DATABASE_NAME=:memory: \
  DATABASE_HOST= DATABASE_USER= DATABASE_PASSWORD= DATABASE_PORT= \
  PRODUCTION=0 SENTRY_DSN= AWS_EC2_METADATA_DISABLED=true make unittest
DATABASE_ENGINE=django.db.backends.sqlite3 DATABASE_NAME=:memory: \
  DATABASE_HOST= DATABASE_USER= DATABASE_PASSWORD= DATABASE_PORT= \
  PRODUCTION=0 SENTRY_DSN= AWS_EC2_METADATA_DISABLED=true make run/migrations/check
```

Use an environment without real provider credentials or inherited application
configuration. The workflow contains the full synthetic environment. Do not copy
production configuration to run these checks.

`Deployment` is disabled in repository Actions settings and must remain disabled
after this change. Its only code trigger is manual `workflow_dispatch`: every
sensitive job also requires `main` and the `confirm_production` input (false by
default). A passing CI or merged PR does not authorize deployment. Re-enabling
and dispatching it require a separate production operation with authorization,
current CI, backup/migration review and a rollback plan. No production dispatch
is needed to validate this change. The gated migrations job provisions the same
pinned uv version before invoking the Makefile; Docker keeps its pip based image.

The first push of a branch changing these workflows must already contain the
corrected deployment trigger; never publish that branch at the old revision first.
Before publishing, confirm Deployment is disabled and inspect active runs without
blindly cancelling them. If reverting the CI change, keep Deployment disabled and
retain its manual-only gates; do not restore automatic deployment on push.

## :rotating_light: linting

```sh
make lint
make format
```

Python formatting uses Ruff 0.14.1 (`make lint/ruff` checks without writing;
`make format/ruff` applies formatting). isort and Flake8 remain separate lint
checks with their existing rules. Terraform and Prettier checks are unchanged.

## Requirements bump

The production lock is `requirements.txt`; `requirements-dev.txt` adds pinned
development tools while constraining all shared packages to production versions.
CI runs `make lock/check` to catch stale dev pins. Review lock diffs before
committing them. Regenerate only the intended lock:

```sh
make -B requirements.txt
make -B requirements-dev.txt
```

These commands use `uv pip compile`; neither requests a dependency upgrade by
default. Docker continues to install the production lock with pip, without uv
in the runtime image. Lambda packaging continues to use its existing Python
3.12 `src/lambdas/requirements.txt` lock.

## Docker

```sh
make docker/build
make docker/run
```

## Démonstration Docker locale

### Lancer l’application web

Avec Docker Compose v2 et les deux dépôts côte à côte, préparer le frontend dans
un checkout de `mynotif_frontend` sans configuration de production. Utiliser les
versions Node.js et npm indiquées par son `package.json`. Pour le checkout avec
`package-lock.json`, exécuter ces commandes depuis la racine de `Mynotif_backend`.

```sh
(
  set -e
  cd ../mynotif_frontend
  npm ci
  REACT_APP_BACKEND_URL='' REACT_APP_NOTIFICATIONS_DISABLED=true npm run build
)
```

Le profil web sert ce build et relaie l’API sur la même origine. Si le frontend
est installé ailleurs, définir `ORDOPRO_DEMO_FRONTEND_BUILD` sur le chemin absolu
d’un dossier `build` préparé avec les mêmes variables. Depuis `Mynotif_backend`,
lancer les services.

```sh
ordopro_demo() {
  docker compose --env-file /dev/null \
    -f docker-compose.demo.yml -f docker-compose.demo.web.yml "$@"
}
ordopro_demo up --build -d
ordopro_demo ps
```

Ouvrir la [page de connexion OrdoPro](http://127.0.0.1:18748/login).

- E-mail `demo@example.test`
- Mot de passe `OrdoPro-demo-local-293`

Le premier lancement du profil web donne à ce compte accès aux patients de
démo déjà présents dans le volume si le compte API utilise encore ses
identifiants de démo initiaux. Depuis l’accueil, ouvrir **Patients** pour
consulter une fiche ou **Ordonnances** pour tester les filtres **Expiré**,
**Expire bientôt** et **Valide**. L’identifiant d’une fiche figure à la fin de
son URL. Par exemple, `/patients/1` correspond au patient d’identifiant `1`.

Réutiliser la fonction `ordopro_demo` dans le même terminal.

| Action                  | Commande                                   |
| ----------------------- | ------------------------------------------ |
| Redémarrer              | `ordopro_demo restart web frontend`        |
| Consulter les journaux  | `ordopro_demo logs --tail=50 web frontend` |
| Arrêter                 | `ordopro_demo stop`                        |
| Relancer après un arrêt | `ordopro_demo up -d`                       |

### Lancer l’API seule

Depuis un checkout, Docker avec Compose v2 suffit. Cette commande construit
l’image démo, applique les migrations, initialise 150 patients (noms et villes
Faker `fr_FR`) et 600 ordonnances synthétiques, puis démarre le serveur :

```sh
docker compose --env-file /dev/null -f docker-compose.demo.yml up --build -d
```

L’API est disponible sur <http://127.0.0.1:8000/swagger/>. Le compte de démo est
`demo@example.invalid`, mot de passe `OrdoPro-demo-local-293`. C’est un compte
normal sans droits administrateur. Les patients et les ordonnances utilisent
les routes privées existantes. Pour obtenir un jeton Bearer :

```sh
curl -sS -X POST http://127.0.0.1:8000/api/v2/auth/sessions/ \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.invalid","password":"OrdoPro-demo-local-293"}'
```

Copier `access_token` dans la variable suivante pour consulter les patients :

```sh
DEMO_ACCESS_TOKEN='<access_token>'
curl -sS 'http://127.0.0.1:8000/api/v2/patients/?page_size=100' \
  -H "Authorization: Bearer $DEMO_ACCESS_TOKEN"
```

La seconde page utilise `page=2`. Repérer le champ `id` dans un résultat et
l’utiliser dans `/api/v2/patients/<id>/prescriptions/` avec le même en-tête
pour consulter les quatre ordonnances associées.

### Données et persistance

Les noms, villes, rues et codes postaux sont générés avec Faker `fr_FR`.
Les téléphones numériques commencent par `0000000`, les identifiants de santé
par `00` (15 chiffres) et les codes de caisse par `000000` (9 chiffres) :
ces valeurs uniques sont volontairement inutilisables. Les fichiers restent
vides. Aucune intégration, messagerie ou tâche d’envoi ne démarre. Les limites de
création du compte gratuit restent applicables aux opérations manuelles.

À l’initialisation, chaque patient a une ordonnance expirée depuis 14 jours, une
qui expire dans 3 jours et deux valides encore 45 et 120 jours. Ces dates sont
conservées au fil des redémarrages et les statuts évoluent avec le temps.

Le projet Compose `ordopro-demo` conserve les données dans le volume
`ordopro-demo_demo_data`. L’API écoute sur la boucle locale au port 8000 et le
profil web au port 18748. L’option `--env-file /dev/null` désactive le chargement
implicite du `.env` par Compose. Le mode DEBUG et les comptes de démonstration
sont réservés aux données fictives locales.

Un redémarrage conserve le volume, les identifiants des lignes et les éditions.
Un volume déjà initialisé conserve ses comptes et son jeu de données.
Une erreur de migration ou de chargement arrête le démarrage avant Gunicorn.
Le chargement est transactionnel.

Pour gérer l’API seule, reprendre le préfixe
`docker compose --env-file /dev/null -f docker-compose.demo.yml` avec
`restart web`, `logs --tail=50 web` ou `stop web` selon l’opération.

`down` conserve le volume pour le prochain démarrage. Pour supprimer
explicitement toutes les données de cette démo et repartir à vide, utiliser
`docker compose --env-file /dev/null -f docker-compose.demo.yml down --volumes`.
La commande `seed_demo` refuse l’exécution sans `ORDOPRO_SEED_DEMO=1`, sans DEBUG,
ou hors de la base SQLite dédiée `/var/lib/ordopro-demo/db.sqlite3`. Faker est
installé uniquement dans le stage Docker `demo` et les dépendances de test ;
l’image construite par défaut conserve sa commande habituelle.

## Terraform

Deployment:

```sh
AWS_PROFILE=<aws_profile> make devops/terraform/plan
```

### Retrait de l’environnement AWS historique

- Conserver l’App Runner historique et ses dépendances jusqu’à la validation
  de la recette publique de l’API ECS et la fin de la fenêtre de retour arrière.
  [Bascule et recette ECS (#301)](https://github.com/mynotif/mynotif-backend/issues/301)
- Conserver l’ancienne zone Route 53 et ses enregistrements pendant au moins
  48 heures après la mise à jour des serveurs de noms du domaine et jusqu’à la
  vérification de la convergence DNS.
  [Guide de migration Route 53](https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/hosted-zones-migrating.html#hosted-zones-migrating-delete-old-hosted-zone)
- Avant tout retrait, vérifier l’inventaire des ressources et de leurs
  dépendances, ainsi que la possibilité de restaurer les sauvegardes des
  données. Obtenir l’accord explicite du responsable de l’exploitation avant
  de donner le feu vert à l’ancien opérateur.

## Learn More

You can learn more in the api rest framework(https://www.django-rest-framework.org/)

You can learn more build API(https://insomnia.rest/)

You can learn more in django(https://www.djangoproject.com/)

## Préparation de la recherche patients M03 (#267)

La recherche v2 est préparée par quatre colonnes privées dérivées, normalisées
NFD → suppression des marques Unicode M → casefold. Les comparaisons restent
SQL, AND entre termes / OR entre firstname, lastname, city et phone. Le schéma v1
reste inchangé. Cette préparation ne rend aucune route v2 disponible à elle seule.

La migration 0014 ajoute les colonnes nullable sans défaut ni index. Le
lock_timeout PostgreSQL 2 s, confirmé explicitement, précède chaque ADD/DROP dans
la même transaction et limite l'attente du bref verrou de métadonnées. 0015
remplit les colonnes par lots de 500, avec protection des sources concurrentes. Le backfill initial ne suffit pas pendant un rolling deploy :
les anciennes instances peuvent toujours écrire des colonnes NULL ou périmées.
Après retrait de tous les anciens écrivains, exécuter explicitement la réparation
puis le contrôle avant activation des lectures v2 (commande de production soumise
à autorisation, aucune exécution production effectuée ici) :

```sh
venv/bin/python src/manage.py repair_patient_search --batch-size 500
venv/bin/python src/manage.py repair_patient_search --check --batch-size 500
```

La commande n'affiche ni identifiant ni donnée métier. Les écritures ORM normales,
partielles et bulk maintiennent ces colonnes; les expressions sur les quatre
sources dans update/bulk sont refusées. SQL brut et anciens écrivains sont hors
invariant. Ne pas activer la recherche tant qu'ils restent actifs. Un rollback
retire les routes v2 d'abord et conserve les colonnes; ne pas annuler la migration
DDL sous des instances qui interrogent ces colonnes.

Tests synthétiques reproductibles, sans .env ni secrets hérités :

```sh
make virtualenv/test
scripts/m03-synthetic.sh make unittest
scripts/m03-synthetic.sh make lint
scripts/m03-synthetic.sh make run/migrations/check
```

La qualification PostgreSQL synthétique distingue les droits ORM du RLS
historique : FORCE RLS sans policy interdit les lignes à un rôle sans BYPASSRLS.
Les tests avec superuser synthétique prouvent l'isolation ORM A/B, sans qualifier
le rôle de production. Aucun changement de policy RLS n'est inclus; le rôle réel
et les journaux PostgreSQL/proxy/hébergement restent à qualifier avant activation.

## Private patient reads v2

M03-C adds Bearer-only, paginated patient reads alongside the existing v1 API.
See [the read contract and privacy/rollout limits](docs/reads-v2.md).
The synthetic environment runner is `scripts/m03-synthetic.sh`; the loopback
HTTP route proof is `scripts/m03-http-proof.py`. These do not qualify production
or the future Android adapters.

Les résumés d’ordonnances v2 sont décrits dans [prescriptions-v2](docs/prescriptions-v2.md), avec les preuves synthétiques et limites dans [Verify #269](docs/agentic/work/269/verify.md).

## Contrat métier C12 — dates et rappels

Le [contrat C12](docs/c12-reminder-contract.md) fixe les règles approuvées et les
cas synthétiques T01–T25. Son adoption documentaire sous #229 ne réalise pas
B06/#236 et ne qualifie ni les envois ni la production.
