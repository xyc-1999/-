import {createRouter,createWebHashHistory} from 'vue-router'
export default createRouter({history:createWebHashHistory(),routes:[
{path:'/login',component:()=>import('../pages/Login.vue')},
{path:'/student',component:()=>import('../pages/StudentChat.vue')},
{path:'/teacher',component:()=>import('../pages/TeacherDesk.vue')},
{path:'/admin',component:()=>import('../pages/AdminConsole.vue')},
{path:'/:pathMatch(.*)*',redirect:'/login'}]})
