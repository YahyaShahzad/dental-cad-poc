/**
 * Boundary classes of the Milestone 2 class diagram -> frontend components (docs/DIAGRAM_CODE_MAPPING.md §1).
 *
 * The prototype screens combine some diagram classes: the case workspace is both CaseDetailPage (status,
 * target confirmation, retry, notifications) and ViewerPage (3D view, margin editing), and ExportPanel is the
 * export step inside it. The diagram's DashboardPage (usage, audit, users, plan) is split over the admin pages.
 */
export { LoginPage } from './pages/LoginPage'
export { RegisterLabPage } from './pages/RegisterLabPage'
export { AcceptInvitationPage } from './pages/AcceptInvitationPage'
export { CaseFormPage } from './pages/CaseFormPage'
export { WorkspacePage as CaseDetailPage, WorkspacePage as ViewerPage } from './workspace/WorkspacePage'
export { ExportStep as ExportPanel } from './workspace/StepPanels'
export { DashboardPage } from './pages/DashboardPage'
export { PlatformRulesPage as PlatformAdminPage } from './pages/AdminPages'
