import { redirect } from 'next/navigation'

// RichFinance renders a fixed demo user, so there is nothing to sign in to.
const SignIn = () => {
  redirect('/')
}

export default SignIn
