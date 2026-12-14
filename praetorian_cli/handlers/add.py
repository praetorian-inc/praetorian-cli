import base64
import datetime
import json
import os.path

import click

from praetorian_cli.handlers.chariot import chariot
from praetorian_cli.handlers.cli_decorators import cli_handler, praetorian_only
from praetorian_cli.handlers.utils import error, parse_configuration_value, parse_kv_entries
from praetorian_cli.sdk.model.globals import AddRisk, Asset, Seed, Kind
from praetorian_cli.ui.entity_resolver import resolve_entity_reference


@chariot.group()
def add():
    """ Add an entity to Guard """
    pass


@add.command()
@cli_handler
@click.option('-g', '--group', '--dns', required=True, help='The group of the asset (e.g., domain name, project ID)')
@click.option('-i', '--identifier', '--name', required=False, help='The specific identifier of the asset (e.g., IP address)')
@click.option('-t', '--type', 'asset_type', required=False, help='The type of the asset (asset, generic, repository, etc.)', default=Kind.ASSET.value)
@click.option('-s', '--status', type=click.Choice([s.value for s in Asset]), required=False,
              default=Asset.ACTIVE.value, help=f'Status of the asset', show_default=True)
@click.option('-f', '--surface', required=False, default='', help=f'Attack surface of the asset', show_default=False)
@click.option('-r', '--resource-type', required=False, default='', help='Cloud resource type (e.g., compute.googleapis.com/Instance, AWS::EC2::Instance)')
def asset(sdk, identifier, group, asset_type, status, surface, resource_type):
    """ Add an asset

    Add an asset to the Guard database. This command requires a group for the asset.
    Optionally, an identifier can be provided to give the asset more specific information,
    such as IP address. If no identifier is provided, the group will be used as the identifier.

    The type can be one of the following: asset, generic, addomain, repository, webapplication,
    gcpresource, awsresource, azureresource, k8sresource, cloudresource.

    For cloud resource types (gcpresource, awsresource, azureresource, k8sresource,
    cloudresource), the --resource-type flag is required.

    \b
    Example assets:
        - A domain name:   reddit.com
        - An IP addresses: 208.67.222.222
        - A CIDR range:    208.67.222.0/24

    \b
    Example usages:
        - guard add asset --group example.com
        - guard add asset --group example.com --identifier 1.2.3.4
        - guard add asset --group internal.example.com --identifier 10.2.3.4 --surface internal
        - guard add asset --group https://example.com --identifier 'Example Web Application' --type webapplication
        - guard add asset --group my-project-id --identifier 'projects/my-proj/zones/us-central1-a/instances/vm1' --type gcpresource --resource-type 'compute.googleapis.com/Instance'
        - guard add asset --group my-cluster --identifier 'default/my-deployment' --type k8sresource --resource-type 'k8s.io/Deployment'
        - guard add asset --group "my-custom-id" --identifier "any string here" --type generic
    """
    cloud_types = {'gcpresource', 'awsresource', 'azureresource', 'k8sresource', 'cloudresource'}
    if asset_type in cloud_types and not resource_type:
        error(f'--resource-type is required for {asset_type} assets')
    if not identifier:
        identifier = group
    sdk.assets.add(group, identifier, asset_type, status, surface, resource_type=resource_type)


@add.command()
@cli_handler
@click.argument('path')
@click.option('-n', '--name', help='Destination path in Guard storage. Without this flag, the file is placed automatically')
@click.option('--public', 'is_public', is_flag=True, default=False, help='Share file with the customer (Praetorian users only)')
@click.option('--praetorian', 'is_praetorian', is_flag=True, default=False,
              help='Store in the Praetorian-only partition, invisible to the customer (Praetorian users only)')
def file(sdk, path, name, is_public, is_praetorian):
    """ Upload a file

    This commands takes the path to a local file and uploads it to the
    Guard file system. The Guard file system is where the platform
    stores proofs of exploit, risk definitions, and other supporting data.

    User files appear in the app at https://guard.praetorian.com/app/files

    \b
    Arguments:
        - PATH: the local file path to the file you want to upload.

    \b
    Example usages:
        - guard add file ./file.txt
        - guard add file ./file.txt --public
        - guard add file ./file.txt --name "custom/path/file.txt"
        - guard add file ./narratives.md --name "reports/narratives.md" --praetorian
    """
    try:
        expanded = os.path.expanduser(path)
        filename = os.path.basename(expanded)
        praetorian = False

        if is_praetorian and is_public:
            error('--praetorian and --public are mutually exclusive: --public shares the file with '
                  'the customer, --praetorian hides it from them.')
        # Reject only when the caller is *known* not to be Praetorian. Profiles
        # that authenticate with an API key carry no `username`, so
        # is_praetorian_user() is False for them even when the key belongs to a
        # Praetorian operator -- gating on it alone would reject the flag on
        # exactly the engagement profiles this is for. When the identity is
        # unknown locally, defer to the backend, which checks the authenticated
        # principal and returns 403 if it is wrong.
        if is_praetorian and sdk.keychain.username() and not sdk.is_praetorian_user():
            error('The --praetorian flag is limited to Praetorian engineers only.')

        if name:
            # if name is provided, use it as the destination path regardless of whether
            # the path follows the Guard file system filepath conventions. If it does not
            # follow the conventions, it will still be uploaded but it will not be
            # displayed in the Guard app UI.
            dest_path = name
            # The destination partition is chosen independently of the destination path:
            # without this, --name pinned every upload to the default partition, so
            # operator-only content (report markdown the Generate Report wizard reads
            # from the Praetorian partition) was unreachable from the CLI.
            praetorian = is_praetorian
        elif is_praetorian:
            # Auto-placement with an explicit --praetorian. This branch exists
            # because is_praetorian_user() is False on API-key profiles, so
            # without it the request would fall through to the customer branch
            # below and silently land in home/shared-by/ with the flag dropped.
            dest_path = f'home/internal/{filename}'
            praetorian = True
        elif sdk.is_praetorian_user():
            if is_public:
                dest_path = f'home/shared-with/{filename}'
            else:
                dest_path = f'home/internal/{filename}'
                praetorian = True
        else:
            dest_path = f'home/shared-by/{filename}'

        sdk.files.add(expanded, dest_path, praetorian=praetorian)
        size = os.path.getsize(expanded)
        click.echo(f'Uploaded {expanded} -> {dest_path} ({size} bytes)')
    except Exception as e:
        error(f'Unable to upload file {path}. Error: {e}')


@add.command()
@cli_handler
@click.argument('path')
@click.option('-n', '--name', help='The risk name definition. Default: the filename used')
def definition(sdk, path, name):
    """ Upload a risk definition

    This commands takes the path to the local file and uploads it to the
    Guard file system as risk definitions. Risk definitions reside
    in the "definitions/" folder in the file system.

    Risk definitions need to be in the Markdown format.

    \b
    Arguments
        - PATH: the local file path to the risk definition file

    \b
    Example usages:
        - guard add definition ./CVE-2024-23049
        - guard add definition ./CVE-2024-23049.updated.md --name CVE-2024-23049
    """
    if name is None:
        name = os.path.basename(path)
    try:
        sdk.definitions.add(path, name)
    except Exception as e:
        error(f'Unable to upload risk definition file {path}. Error: {e}')


@add.command()
@cli_handler
def webhook(sdk):
    """ Generate an authenticated URL for posting assets and risks

    The command prints the URL of the webhook generated. If the webhook
    is already present, you need to first delete it before generating
    a new one.

    \b
    Example usages:
        - guard add webhook
    """
    if sdk.webhook.get_record():
        click.echo('There is an existing webhook. Delete it first before adding a new one.')
    else:
        click.echo(sdk.webhook.upsert())


@add.command()
@cli_handler
@click.argument('name', required=True)
@click.option('-a', '--asset', required=True,
              help='Existing asset key, hostname, IP, or friendly name')
@click.option('-s', '--status', type=click.Choice([s.value for s in AddRisk]), required=True,
              help=f'Status of the risk')
@click.option('-cap', '--capability', default='', help='Capability that discoverd the risk')
@click.option('--title', '-t', default=None, help='Human-readable title for the risk')
@click.option('-g', '--tag', 'tags', multiple=True, help='Tag for the risk (can be specified multiple times)')
def risk(sdk, name, asset, status, capability, title, tags):
    """ Add a risk

    This command adds a risk to Guard. A risk must have an associated asset.
    The asset may be specified by its canonical key, hostname, IP, or friendly
    name. Ambiguous values open a selector in interactive terminals.

    \b
    Arguments:
        - NAME: the name of the risk. For example, "CVE-2024-23049".

    \b
    Example usages:
        - guard add risk CVE-2024-23049 --asset "#asset#example.com#1.2.3.4" --status TI
        - guard add risk CVE-2024-23049 --asset "#asset#example.com#1.2.3.4" --status TC
        - guard add risk CVE-2024-23049 --asset "#asset#example.com#1.2.3.4" --status TC --capability red-team
        - guard add risk CVE-2024-23049 --asset "#asset#example.com#1.2.3.4" --status TI --tag critical --tag needs-review
    """
    asset_key = resolve_entity_reference(sdk, asset, 'asset')
    sdk.risks.add(asset_key, name, status, capability, title, tags)


@add.command()
@cli_handler
@click.option('-f', '--file', 'local_filepath', required=True,
              type=click.Path(exists=True, dir_okay=False),
              help='Path to the local .apk file')
@click.option('-n', '--name', 'chariot_filepath',
              help='Destination path in Guard storage. Defaults to the file name.')
def apk(sdk, local_filepath, chariot_filepath):
    """ Upload an Android APK and register it as an asset

    Uploads the APK and registers it, creating an asset keyed '#apk#<package>'. The
    package name is read from the APK's own manifest rather than supplied, so
    re-uploading a newer build of the same application updates that asset instead of
    creating a second one.

    \b
    Example usages:
        - guard add apk --file ./bank-app.apk
        - guard add apk --file ./bank-app.apk --name engagements/acme/bank-app.apk
    """
    result = sdk.apks.add(local_filepath, chariot_filepath)
    key = result.get('key', '')
    version = result.get('versionName', '')
    click.echo(f"Registered {key}" + (f" (version {version})" if version else ""))


@add.command()
@cli_handler
@click.option('-k', '--key', required=True,
              help='Key or friendly reference of the entity to scan')
@click.option('-c', '--capability', 'capabilities', multiple=True,
              help='Capabilities to run (can be specified multiple times)')
@click.option('-g', '--config', help='JSON configuration string')
@click.option('-s', '--credential', 'credentials', multiple=True,
              help='Credential ID to use with the job. On a web application, the saved login to scan as')
def job(sdk, key, capabilities, config, credentials):
    """ Schedule scan jobs for an asset, port, web application, or other entity

    Without --capability, this schedules the scans that apply to the entity.
    Make sure to quote the key, since it contains the "#" sign.

    \b
    Example usages:
        - guard add job --key "#asset#example.com#1.2.3.4"
        - guard add job --key "#asset#example.com#1.2.3.4" -c subdomain -c portscan
        - guard add job --key "#port#tcp#22#asset#example.com#1.2.3.4" -c ssh
        - guard add job --key "#webapplication#https://app.example.com/" -c crawler --config '{"run-type":"automatic-crawl"}'
        - guard add job --key "#webapplication#https://app.example.com/" -c crawler --credential "e4644f37-6985-40b4-8d07-5311516d98f1"
    """
    key = resolve_entity_reference(sdk, key, None)
    sdk.jobs.add(key, capabilities, config, credentials)


@add.command()
@cli_handler
@click.option('-k', '--key', required=True,
              help='Existing asset/risk key or friendly reference')
@click.option('-n', '--name', required=True, help='Name of the attribute')
@click.option('-v', '--value', required=True, help='Value of the attribute')
def attribute(sdk, key, name, value):
    """ Add an attribute for an asset or risk

    This command adds a name-value attribute for the specified asset or risk.

    \b
    Example usages:
        - guard add attribute --key "#risk#www.example.com#CVE-2024-23049" --name https --value 443
        - guard add attribute --key "#asset#www.example.com#www.example.com" --name id --value "arn:aws:route53::1654874321:hostedzone/Z0000000EJBHGTFTGH3"
    """
    key = resolve_entity_reference(sdk, key, None)
    sdk.attributes.add(key, name, value)


@add.command()
@cli_handler
@click.option('-t', '--type', 'seed_type', default='asset', help='Asset type (e.g., asset, addomain)')
@click.option('-s', '--status', type=click.Choice([s.value for s in Seed]),
              default=Seed.PENDING.value, help='The status of the seed', show_default=True)
@click.option('-f', '--field', 'field_list', multiple=True, 
              help='Field in format name:value (can be specified multiple times)')
def seed(sdk, seed_type, status, field_list):
    """ Add a seed

    Add a seed to the Guard database. Seeds are now assets with special labeling.
    You can specify the asset type and provide dynamic fields using --fields.

    \b
    Example usages:
        - guard add seed --type asset --field dns:example.com
        - guard add seed --type asset --field dns:example.com --status A
        - guard add seed --type asset --field dns:example.com --field name:1.2.3.4
        - guard add seed --type addomain --field domain:corp.local --field objectid:S-1-5-21-2701466056-1043032755-2418290285
    """
    # Collect dynamic fields from the --fields option
    dynamic_fields = {}
    
    # Parse field_list entries (name:value format)
    for field in field_list:
        if ':' in field:
            # Split only once to allow colons in the value
            name, value = field.split(':', 1)
            dynamic_fields[name] = value
        else:
            error(f"Field '{field}' is not in the format name:value")
            return
    
    # Call the updated add method with type and dynamic fields
    sdk.seeds.add(status=status, seed_type=seed_type, **dynamic_fields)


@add.command()
@cli_handler
@click.option('-t', '--type', required=True, help='Preseed type')
@click.option('-l', '--title', required=True, help='Preseed title')
@click.option('-v', '--value', required=True, help='Preseed value')
@click.option('-s', '--status', required=False, default='A', help='Preseed status', show_default=True)
def preseed(sdk, type, title, value, status):
    """ Add a preseed

    This command adds a preseed to the Guard database.
    Preseeds default to ACTIVE and cannot be added as PENDING.

    \b
    Example usages:
        - guard add preseed -t "whois+company" -l "Example Company" -v "example company"
        - guard add preseed --type "whois+company" --title "Example Company" --value "example company" --status "A"
    """
    sdk.preseeds.add(type, title, value, status)


@add.command()
@cli_handler
@click.option('-n', '--name', required=True, help='Name of the setting')
@click.option('-v', '--value', required=True, help='Value of the setting')
def setting(sdk, name, value):
    """ Add a setting

    This command adds a name-value setting.

    \b
    Example usages:
        - guard add setting --name "rate-limit" --value '{"capability-rate-limit": 100}'
    """
    sdk.settings.add(name, value)


@add.command()
@cli_handler
@click.option('-n', '--name', required=True, help='Name of the configuration')
@click.option('-e', '--entry', required=False, multiple=True,
              help='Key-value pair in format key=value. Can be specified multiple times to set multiple values.')
@click.option('--string', 'string_value', required=False,
              help='Set the configuration value to a string')
@click.option('--integer', 'integer_value', required=False,
              help='Set the configuration value to an integer')
@click.option('--float', 'float_value', required=False,
              help='Set the configuration value to a floating point number')
@praetorian_only
def configuration(sdk, name, entry, string_value, integer_value, float_value):
    """ Add a configuration

    This command adds, or overwrites if exists, a configuration value.

    Configuration values can be provided as a mapping of key-value pairs using
    ``--entry`` (the previous behavior), or as primitive values using
    ``--string``, ``--integer``, or ``--float``.

    \b
    Example usages:
        - guard add configuration --name "nuclei" --entry extra-tags=http,sql --entry something=else
        - guard add configuration --name "billing-status" --string PAID_MS
        - guard add configuration --name "request-timeout" --integer 60
        - guard add configuration --name "scoring-threshold" --float 0.85
    """
    config_value = parse_configuration_value(entry, string_value, integer_value, float_value)
    sdk.configurations.add(name, config_value)


@add.command()
@cli_handler
@click.option('-n', '--name', required=True, help='Name of the API key')
@click.option('-e', '--expires', required=True, help='Duration until key expiration, in days', type=int)
def key(sdk, name, expires):
    """ Add an API key

    This command creates a new API key for authentication.

    \b
    Example usages:
        - guard add key --name "my-automation-key"
        - guard add key --name "ci-cd-key"
    """

    expiresT = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=expires)
    result = sdk.keys.add(name, expires=expiresT.strftime('%Y-%m-%dT%H:%M:%SZ'))
    if 'secret' not in result:
        click.echo(f"Error: secret value was not present in the response")
        return
    click.echo(f'API key created: {result.get("key", "N/A")}')
    click.echo(f'Secret (save this, it will not be shown again): {result["secret"]}')


@add.command()
@cli_handler
@click.option('-u', '--url', required=True, help='The full URL of the page')
@click.option('-p', '--parent', required=False, help='Optional key of the parent WebApplication')
def webpage(sdk, url, parent):
    """ Add a Webpage

    Add a web page to the Guard database. Webpages can optionally be associated
    with a parent WebApplication or exist independently.

    \b
    Example usages:
        - guard add webpage --url https://app.example.com/login
        - guard add webpage --url https://app.example.com/admin --parent "#webapplication#https://app.example.com"
    """
    sdk.webpage.add(url, parent)


@add.group(invoke_without_command=True)
@cli_handler
@click.option('-r', '--resource-key', help='The resource key for the credential (e.g., account key)')
@click.option('-c', '--category',
              type=click.Choice(['integration', 'cloud', 'env-integration']),
              help='The category of the credential')
@click.option('-t', '--type', 'cred_type',
              help='The type of credential (aws, gcp, azure, static-token, ssh-key, '
                   'json-credential, active-directory, burp-authentication, web-auth, etc.)')
@click.option('-l', '--label', help='A human-readable label for the credential')
@click.option('-p', '--param', 'parameters', multiple=True,
              help='Parameter in format key=value (can be specified multiple times)')
@click.pass_context
def credential(ctx, sdk, resource_key, category, cred_type, label, parameters):
    """ Add a credential

    Without a subcommand, adds a credential generically — you provide all of category,
    type, label, and params. Use the typed subcommands (e.g. `webauth`) for friendlier
    UX when adding a known credential type.

    \b
    Example usages:
        - guard add credential --resource-key "C.0c6cf7104f516b08-OGMPG" --category env-integration --type active-directory --label "Robb Stark" --param username=robb.stark --param password=sexywolfy --param domain=north.sevenkingdoms.local
        - guard add credential -r "C.example-key" -c cloud -t aws --label "AWS Production" -p region=us-east-1 -p role_arn=arn:aws:iam::123456789012:role/MyRole
        - guard add credential -r "C.example-key" -c integration -t static-token --label "API Token" -p token=abc123xyz
    """
    if ctx.invoked_subcommand is not None:
        return

    missing = [name for name, val in
               [('--resource-key', resource_key), ('--category', category),
                ('--type', cred_type), ('--label', label)] if not val]
    if missing:
        error(f"Missing required option(s): {', '.join(missing)}")

    params = parse_kv_entries(parameters, label='Param')

    try:
        result = sdk.credentials.add(resource_key, category, cred_type, label, params)
        click.echo(json.dumps(result, indent=2))
    except Exception as e:
        error(f'Unable to add credential. Error: {e}')


@credential.command('active-directory')
@cli_handler
@click.option('-e', '--endpoint', 'endpoint_ids', multiple=True, required=True,
              help='Authorized Aegis v2 endpoint ID (repeatable)')
@click.option('-l', '--label', required=True, help='Credential display name')
@click.option('-d', '--domain', required=True, help='Active Directory domain')
@click.option(
    '--auth-type',
    type=click.Choice(['password', 'hash', 'keytab', 'ccache']),
    default='password',
    show_default=True,
)
@click.option('-u', '--username', help='Username for password/hash authentication')
@click.option('--principal', help='Kerberos principal for keytab authentication')
@click.option('--secret-env', help='Environment variable holding a password or NT hash')
@click.option(
    '--credential-file',
    type=click.Path(exists=True, dir_okay=False, readable=True),
    help='Keytab or ccache file; read locally and sent as base64',
)
def credential_active_directory(
    sdk,
    endpoint_ids,
    label,
    domain,
    auth_type,
    username,
    principal,
    secret_env,
    credential_file,
):
    """Create an Active Directory credential authorized for Aegis endpoints.

    Passwords and hashes are requested with hidden input unless --secret-env is
    used. Secret values are never accepted as command arguments or echoed.

    \b
    Example:
        guard add credential active-directory --endpoint <endpoint-id> \\
          --label "Internal AD" --domain corp.example --username svc-hunt
    """
    material = _active_directory_material(
        auth_type,
        username,
        principal,
        secret_env,
        credential_file,
    )
    try:
        result = sdk.credentials.add_active_directory(
            label,
            endpoint_ids,
            domain,
            auth_type,
            **material,
        )
    except Exception as exc:
        error(f'Unable to add Active Directory credential. Error: {exc}')
    click.echo(json.dumps(result, indent=2))


def _active_directory_material(
    auth_type,
    username,
    principal,
    secret_env,
    credential_file,
):
    if auth_type in ('password', 'hash'):
        username = username or click.prompt('Username')
        secret = _credential_secret(
            secret_env,
            'Password' if auth_type == 'password' else 'NT hash',
            confirmation=auth_type == 'password',
        )
        field = 'password' if auth_type == 'password' else 'hash'
        return {'username': username, field: secret}

    if not credential_file:
        raise click.UsageError(
            f'--credential-file is required for {auth_type} authentication'
        )
    with open(credential_file, 'rb') as credential_stream:
        encoded = base64.b64encode(credential_stream.read()).decode('ascii')
    if auth_type == 'keytab':
        principal = principal or click.prompt('Kerberos principal')
        return {'principal': principal, 'keytabBase64': encoded}
    return {'ccacheBase64': encoded}


def _credential_secret(environment_variable, prompt, confirmation=False):
    if environment_variable:
        value = os.environ.get(environment_variable)
        if not value:
            raise click.UsageError(
                f'environment variable {environment_variable!r} is empty or unset'
            )
        return value
    return click.prompt(
        prompt,
        hide_input=True,
        confirmation_prompt=confirmation,
    )


@credential.command('webauth')
@cli_handler
@click.option('-k', '--resource-key', required=True,
              help='Web-application key (e.g., #webapplication#https://app.example.com)')
@click.option('-l', '--label', required=True, help='A human-readable label for the credential')
@click.option('-H', '--header', 'headers', multiple=True, required=True,
              help='Header in format Name=Value (can be specified multiple times)')
def credential_webauth(sdk, resource_key, label, headers):
    """ Add a static-token web-auth credential to a WebApplication.

    Persists a header bag (e.g. an Authorization bearer token) that Chariot
    capabilities and Burp Enterprise will use when scanning the target.

    \b
    Example usage:
        - guard add credential webauth -k "#webapplication#https://app.example.com" -l "Prod token" -H "Authorization=Bearer abc123" -H "X-Tenant=acme"
    """
    headers_dict = parse_kv_entries(headers, label='Header')
    return _add_webauth(sdk, resource_key, label, {'method': 'static-token', 'headers': headers_dict})


def _add_webauth(sdk, resource_key, label, parameters):
    """Send a web-auth credential to the broker and echo the response. Returns the result."""
    try:
        result = sdk.credentials.add(resource_key, 'env-integration', 'web-auth', label, parameters)
    except Exception as e:
        error(f'Unable to add web-auth credential. Error: {e}')
    click.echo(json.dumps(result, indent=2))
    return result


@credential.command('webauth-discover')
@cli_handler
@click.option('-k', '--resource-key', required=True,
              help='Web-application key (e.g., #webapplication#https://app.example.com)')
@click.option('-l', '--label', required=True, help='A human-readable label for the credential')
@click.option('--login-url', required=True, help='URL of the login page for the recorder agent to drive')
@click.option('-i', '--input', 'inputs', multiple=True, required=True,
              help='Login input as key=value (e.g. username=alice, password=s3cret). Repeatable.')
@click.option('--hint', default=None,
              help='Free-text guidance for the recorder agent (e.g. "MFA via authenticator app")')
def credential_webauth_discover(sdk, resource_key, label, login_url, inputs, hint):
    """ Add a discover-login web-auth credential (AI records the login flow).

    A recorder agent drives a browser through the login at --login-url using
    the supplied inputs, then commits a replayable recipe for you. This is the
    recommended path for browser-based logins — far more reliable than
    hand-authoring browser steps in a recipe. Follow the recorder run with
    `guard get conversation <id> --watch` using the returned conversation_id.

    \b
    Example usage:
        - guard add credential webauth-discover -k "#webapplication#https://app.example.com" -l "Admin" --login-url https://app.example.com/login -i username=alice -i password=s3cret
    """
    inputs_dict = parse_kv_entries(inputs, label='Input')
    parameters = {'method': 'discover-login', 'login_url': login_url, 'inputs': inputs_dict}
    if hint:
        parameters['hint'] = hint
    _add_webauth(sdk, resource_key, label, parameters)


@credential.command('webauth-recipe')
@cli_handler
@click.option('-k', '--resource-key', required=True,
              help='Web-application key (e.g., #webapplication#https://app.example.com)')
@click.option('-l', '--label', required=True, help='A human-readable label for the credential')
@click.option('--steps', 'steps_file', required=True, type=click.File('r'),
              help='Path to a JSON file containing the recipe steps array (see step reference below)')
@click.option('-i', '--input', 'inputs', multiple=True,
              help='Recipe input as key=value, referenced as {{key}} in steps (e.g. username=alice). Repeatable.')
def credential_webauth_recipe(sdk, resource_key, label, steps_file, inputs):
    """ Add a dynamic-login web-auth credential from a recipe.

    A recipe is a JSON array of steps that logs in and captures the resulting
    auth header, replayed before each scan. PREFER HTTP-BASED STEPS
    (http/extract/capture) — they replay reliably. For browser-driven logins
    (SPAs, MFA, JS-set cookies) use `webauth-discover` instead; hand-authored
    browser steps are brittle.

    \b
    HTTP-based step reference:
        - http     {method, url, headers?, body?}  send a request; fields take {{vars}}
        - extract  {from, save_as, jsonpath?|regex?}  bind a var from the last response
                     from: "response_body" (needs jsonpath OR one-group regex),
                           "response_header:<Name>", "response_cookie:<Name>",
                           "request_header:<Name>"
        - capture  {name, value}  write an output header (value takes {{vars}})  [required]
    Browser steps (discouraged — use webauth-discover): navigate, click, type,
    totp, cookie, load_request.

    \b
    Example recipe.json (POST login, pull token from JSON, set Authorization):
        [
          {"kind": "http", "method": "POST", "url": "https://app.example.com/api/login",
           "headers": {"Content-Type": "application/json"},
           "body": "{\\"user\\":\\"{{username}}\\",\\"pass\\":\\"{{password}}\\"}"},
          {"kind": "extract", "from": "response_body", "jsonpath": "$.token", "save_as": "token"},
          {"kind": "capture", "name": "Authorization", "value": "Bearer {{token}}"}
        ]

    \b
    Example usage:
        - guard add credential webauth-recipe -k "#webapplication#https://app.example.com" -l "API login" --steps recipe.json -i username=alice -i password=s3cret
    """
    inputs_dict = parse_kv_entries(inputs, label='Input') if inputs else {}
    try:
        steps = json.load(steps_file)
    except json.JSONDecodeError as e:
        error(f'--steps is not valid JSON: {e}')

    # The backend validates the recipe schema; we only ensure it is valid JSON.
    _add_webauth(sdk, resource_key, label, {'method': 'dynamic-login', 'steps': steps, 'inputs': inputs_dict})
