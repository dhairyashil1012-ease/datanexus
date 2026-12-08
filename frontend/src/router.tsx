import { createBrowserRouter, Navigate } from 'react-router-dom'

import { AppShell } from '@/components/layout/AppShell'
import { DashboardPage } from '@/pages/DashboardPage'
import { JobsPage } from '@/pages/JobsPage'
import { JobCreatePage } from '@/pages/JobCreatePage'
import { JobDetailPage } from '@/pages/JobDetailPage'
import { JobAssetsPage } from '@/pages/JobAssetsPage'
import { LoginPage } from '@/pages/LoginPage'
import { DatasetsPage } from '@/pages/annotation/DatasetsPage'
import { DatasetDetailPage } from '@/pages/annotation/DatasetDetailPage'
import { AssignmentsPage } from '@/pages/annotation/AssignmentsPage'
import { AssignmentNewPage } from '@/pages/annotation/AssignmentNewPage'
import { AssignmentDetailPage } from '@/pages/annotation/AssignmentDetailPage'
import { ReviewPage } from '@/pages/annotation/ReviewPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { ProjectsPage } from '@/pages/projects/ProjectsPage'
import { ProjectNewPage } from '@/pages/projects/ProjectNewPage'
import { ProjectDetailPage } from '@/pages/projects/ProjectDetailPage'
import { TeamPage } from '@/pages/TeamPage'
import { ActivityPage } from '@/pages/ActivityPage'
import { SettingsPage } from '@/pages/SettingsPage'

export const router = createBrowserRouter([
  {
    path: '/login',
    element: <LoginPage />,
  },
  {
    path: '/',
    element: <AppShell />,
    children: [
      { index: true, element: <DashboardPage /> },
      { path: 'dashboard', element: <Navigate to="/" replace /> },
      // Primary 5-section unified routes
      { path: 'projects', element: <ProjectsPage /> },
      { path: 'projects/new', element: <ProjectNewPage /> },
      { path: 'projects/:projectId', element: <ProjectDetailPage /> },
      { path: 'team', element: <TeamPage /> },
      { path: 'activity', element: <ActivityPage /> },
      { path: 'settings', element: <SettingsPage /> },

      // Legacy direct routes and backwards-compatible fallbacks
      { path: 'jobs', element: <JobsPage /> },
      { path: 'jobs/new', element: <JobCreatePage /> },
      { path: 'jobs/:jobId', element: <JobDetailPage /> },
      { path: 'jobs/:jobId/assets', element: <JobAssetsPage /> },
      { path: 'credentials', element: <Navigate to="/settings" replace /> },
      { path: 'nas', element: <Navigate to="/settings" replace /> },

      // Annotation routes
      { path: 'annotation/datasets', element: <DatasetsPage /> },
      { path: 'annotation/datasets/:datasetId', element: <DatasetDetailPage /> },
      { path: 'annotation/assignments', element: <AssignmentsPage /> },
      { path: 'annotation/assignments/new', element: <AssignmentNewPage /> },
      { path: 'annotation/assignments/:assignmentId', element: <AssignmentDetailPage /> },
      { path: 'annotation/reviews', element: <ReviewPage /> },
      { path: 'annotation/users', element: <Navigate to="/team" replace /> },
      { path: 'annotation/operations', element: <Navigate to="/activity" replace /> },
      { path: 'annotation/jobs', element: <Navigate to="/activity" replace /> },
      { path: 'annotation/audit', element: <Navigate to="/activity" replace /> },

      // Direct convenience shortcuts
      { path: 'datasets', element: <Navigate to="/annotation/datasets" replace /> },
      { path: 'datasets/:id', element: <Navigate to="/annotation/datasets" replace /> },
      { path: 'assignments', element: <Navigate to="/annotation/assignments" replace /> },
      { path: 'assignments/new', element: <Navigate to="/annotation/assignments/new" replace /> },
      { path: 'reviews', element: <Navigate to="/annotation/reviews" replace /> },
      { path: 'users', element: <Navigate to="/team" replace /> },
      { path: 'operations', element: <Navigate to="/activity" replace /> },
      { path: 'sync-jobs', element: <Navigate to="/activity" replace /> },
      { path: 'audit', element: <Navigate to="/activity" replace /> },

      { path: '*', element: <NotFoundPage /> },
    ],
  },
])
