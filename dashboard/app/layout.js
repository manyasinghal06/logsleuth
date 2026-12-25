import "./globals.css";

export const metadata = {
  title: "LogSleuth",
  description: "An AI agent that investigates incidents in a microservice system",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}