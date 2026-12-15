<script setup>
import {labels} from '../api/contracts'
defineProps({task:Object})
const hours=import.meta.env.VITE_TEACHER_HOURS||'暂未公布'
</script><template><div class="notice" role="status">{{labels[task.status]}} · 教师服务时段：{{hours}}<slot/></div></template>
