import { AppSidebar } from "@/core/components/dashboard/app-sidebar"
import { SiteHeader } from "@/core/components/dashboard/site-header"
import { BottomNavigation } from "@/core/components/BottomNavigation"
import { ScrollToTop } from "@/core/components/ScrollToTop"
import { useFullscreen } from "@/core/hooks/useFullscreen"
import {
    SidebarInset,
    SidebarProvider,
} from "@/core/components/ui/sidebar"

import { Outlet, useLocation } from "react-router-dom"



export default function Dashboard() {
    const { isFullscreen } = useFullscreen();
    const { pathname } = useLocation();
    // the scout dashboard is the app's front page: full screen, with its own navigation (Tools opens every page below)
    if (pathname === "/" || pathname === "/video-scout") return <Outlet />;

    return (
        <SidebarProvider
            style={
                {
                    "--sidebar-width": "calc(var(--spacing) * 72)",
                    "--header-height": "calc(var(--spacing) * 12)",
                } as React.CSSProperties
            }
        >
            <AppSidebar variant="inset" />
            <SidebarInset>
                <SiteHeader />
                <ScrollToTop />
                <div
                    className="2xl:pb-0 !2xl:pt-0"
                >
                    <Outlet />
                </div>
                {!isFullscreen && <BottomNavigation />}
            </SidebarInset>
        </SidebarProvider>
    )
}
