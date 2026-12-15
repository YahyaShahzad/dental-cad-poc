import { Link, useParams } from 'react-router-dom'
import { Button, Card, NotInPoc } from '../components/ui'
import './pages.css'

/** AcceptInvitationPage «boundary» (UC20 Accept invitation): openInvitation, redirectToIdentityProvider,
 *  completeInvitation, showError. Not part of the POC: structure only (InvitationController returns 501). */
export function AcceptInvitationPage() {
  const { token } = useParams()
  return (
    <div className="login-bg">
      <Card className="login-card">
        <div className="brand">Join your lab</div>
        <div className="caption">Invitation {token ? `${token.slice(0, 8)}…` : ''}</div>
        <div style={{ marginTop: 18, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <NotInPoc>Invitations and sign-in through an identity provider are not built. A Lab Admin adds users with a password under Users.</NotInPoc>
          <Button variant="primary" disabled>Accept and sign in</Button>
        </div>
        <p className="hint"><Link to="/login">Back to sign in</Link></p>
      </Card>
    </div>
  )
}
