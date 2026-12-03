// Microsoft Graph application permissions for the audit collector (BUILD-SPEC 6.5, 6.8), with the
// Microsoft Graph Bicep extension (v1.0). Deployed only when useGraphBicepExtension is true.
// The deploying identity needs Privileged Role Administrator or Global Administrator. Without it,
// set USE_GRAPH_BICEP_EXTENSION=false and have an admin run scripts/05-grant-graph-permissions.ps1.
// App role IDs are resolved by permission name from the Graph service principal, never hard-coded.

extension microsoftGraphV1

@description('Object ID of the collector Function App system-assigned identity.')
param principalId string

@description('Also grant User.Read.All (syncUserDirectory).')
param grantUserRead bool = false

@description('Also grant GroupMember.ReadBasic.All (syncUserDirectory limited to testUserGroupId; "List group members", Microsoft Graph v1.0).')
param grantGroupMemberRead bool = false

// The Graph extension looks up an existing service principal by appId. This is Microsoft Graph's
// well-known application ID (Microsoft Graph documentation), not a tenant-specific value.
var microsoftGraphAppId = '00000003-0000-0000-c000-000000000000'

var permissions = concat(
  [ 'AuditLogsQuery.Read.All' ],
  grantUserRead ? [ 'User.Read.All' ] : [],
  grantGroupMemberRead ? [ 'GroupMember.ReadBasic.All' ] : []
)

resource graph 'Microsoft.Graph/servicePrincipals@v1.0' existing = {
  appId: microsoftGraphAppId
}

resource appRoleAssignments 'Microsoft.Graph/appRoleAssignedTo@v1.0' = [
  for permission in permissions: {
    appRoleId: filter(graph.appRoles, role => role.value == permission)[0].id
    principalId: principalId
    resourceId: graph.id
  }
]

output grantedPermissions array = permissions
