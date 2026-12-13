// Centers the auth card in the viewport without the app shell or navigation.

export default function AuthLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="flex min-h-screen items-center justify-center px-6">
      {children}
    </div>
  );
}
