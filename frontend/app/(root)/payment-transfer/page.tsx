import { redirect } from 'next/navigation'

// RichFinance does not move money itself, so the transfer flow redirects home.
const Transfer = () => {
  redirect('/')
}

export default Transfer
