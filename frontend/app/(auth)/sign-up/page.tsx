import { redirect } from 'next/navigation'

// RichFinance renders a fixed demo user, so there is nothing to sign up for.
const SignUp = () => {
  redirect('/')
}

export default SignUp
