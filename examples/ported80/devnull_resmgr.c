/* devnull_resmgr.c - examples/legacy71/devnull_resmgr.c ported to QNX OS 8.0. */
#include <errno.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>

static resmgr_connect_funcs_t connect_funcs;
static resmgr_io_funcs_t      io_funcs;
static iofunc_attr_t          attr;
static char banner[] = "hello from qnx\n";

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_read_verify(ctp, msg, ocb, NULL);            /* QD401 */
    if (status != EOK) {
        return status;
    }
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) {
        return ENOSYS;
    }
    size_t n = strlen(banner);
    size_t off = (size_t)ocb->offset;
    size_t left = off < n ? n - off : 0;
    if (left > msg->i.nbytes) {
        left = msg->i.nbytes;
    }
    MsgReply(ctp->rcvid, (long)left, banner + off, left);
    ocb->offset += left;
    return _RESMGR_NOREPLY;                                           /* QD403: no double reply */
}

static int io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_write_verify(ctp, msg, ocb, NULL);           /* QD402 */
    if (status != EOK) {
        return status;
    }
    if (_IO_WRITE_GET_NBYTES(msg) > 4096)
        return EFBIG;                                                 /* QD113 */
    _IO_SET_WRITE_NBYTES(ctp, _IO_WRITE_GET_NBYTES(msg));
    return EOK;
}

int main(void)
{
    dispatch_t *dpp = dispatch_create();
    dispatch_context_t *ctp;
    resmgr_attr_t rattr;

    memset(&rattr, 0, sizeof(rattr));
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read = io_read;
    io_funcs.write = io_write;
    iofunc_attr_init(&attr, S_IFCHR | 0666, NULL, NULL);
    resmgr_attach(dpp, &rattr, "/dev/hello", _FTYPE_ANY, 0, &connect_funcs, &io_funcs, &attr);

    ctp = dispatch_context_alloc(dpp);
    for (;;) {
        ctp = dispatch_block(ctp);
        dispatch_handler(ctp);
    }
}
