import MobileNav from "@/components/MobileNav";
import Sidebar from "@/components/Sidebar";
import { DEMO_USER } from "@/constants";
import Image from "next/image";

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <main className="flex h-screen w-full font-inter">
      <Sidebar user={DEMO_USER} />

      <div className="flex size-full flex-col">
        <div className="root-layout">
          <Image src="/icons/logo.svg" width={30} height={30} alt="RichFinance logo" />
          <div>
            <MobileNav user={DEMO_USER} />
          </div>
        </div>
        {children}
      </div>
    </main>
  );
}
